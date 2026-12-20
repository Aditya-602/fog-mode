"""Trips: validating input, running the risk logic on them, presenting them.

Two clocks. Real time drives TTLs and leases. Each trip also has its own clock,
which starts at creation and runs `speed` times faster, so a 90-minute fog
scenario can be shown in minutes. All train times and alert cooldowns use the
trip's clock.
"""

from __future__ import annotations

import secrets
import unicodedata
from datetime import datetime, timedelta, timezone
from typing import Optional

import risk
from log import log
from providers import SCENARIOS, TrainProvider, TripQuery
from stations import FOOTBRIDGE, MODES, station_name, transfer_time

MAX_SPEED = 60
MAX_AHEAD = timedelta(days=3)
KEEP_AFTER_TRIP_S = 24 * 3600  # DynamoDB TTL
CLOSE_AFTER_DEPARTURE = timedelta(minutes=30)
HISTORY_LIMIT = 120

MAX_TEXT = 60


def _valid_text(value: str) -> bool:
    """Letters, marks and digits of any script (so कानपुर works), plus a little
    punctuation. No '.', ':' or '/', so user text can't put a link in an alert."""
    return 0 < len(value) <= MAX_TEXT and all(
        c in " ,()&'-" or unicodedata.category(c)[0] in "LMN" for c in value
    )


class ValidationError(Exception):
    def __init__(self, errors: list[str]):
        super().__init__("; ".join(errors))
        self.errors = errors


# ------------------------------------------------------------------- input


def parse_trip(body, now: int) -> dict:
    """Turn an API request into a new trip item, or raise ValidationError."""
    if not isinstance(body, dict):
        raise ValidationError(["body must be a JSON object"])
    errors: list[str] = []

    def text(obj, key, label):
        value = obj.get(key)
        value = value.strip() if isinstance(value, str) else ""
        if not _valid_text(value):
            errors.append(f"{label} is required: up to 60 letters, digits, spaces or , ( ) & ' -")
        return value

    def when(obj, key, label) -> Optional[datetime]:
        try:
            value = datetime.fromisoformat(obj.get(key))
            if value.utcoffset() is None:
                raise ValueError
            return value.replace(microsecond=0)
        except (TypeError, ValueError):
            errors.append(f"{label} must be an ISO 8601 time with a UTC offset")
            return None

    def leg(name):
        obj = body.get(name)
        if not isinstance(obj, dict):
            errors.append(f"{name} is required")
            return None
        parsed = {
            "train": text(obj, "train", f"{name}.train"),
            "station": text(obj, "station", f"{name}.station"),
            "departure": when(obj, "departure", f"{name}.departure"),
            "arrival": when(obj, "arrival", f"{name}.arrival"),
        }
        if parsed["departure"] and parsed["arrival"] and parsed["arrival"] <= parsed["departure"]:
            errors.append(f"{name}.arrival must be after {name}.departure")
        return parsed

    station = text(body, "transfer_station", "transfer_station").upper()
    leg1, leg2 = leg("leg1"), leg("leg2")

    mode = body.get("transfer_mode", FOOTBRIDGE)
    if mode not in MODES:
        errors.append(f"transfer_mode must be one of: {', '.join(MODES)}")
    scenario = body.get("scenario", "fog_buildup")
    if not isinstance(scenario, str) or scenario not in SCENARIOS:
        errors.append(f"scenario must be one of: {', '.join(SCENARIOS)}")
    speed = body.get("speed", 1)
    if type(speed) is not int or not 1 <= speed <= MAX_SPEED:
        errors.append(f"speed must be a whole number from 1 to {MAX_SPEED}")

    if leg1 and leg2 and leg1["arrival"] and leg2["departure"]:
        now_dt = _dt(now)
        if leg2["departure"] <= leg1["arrival"]:
            errors.append("leg2.departure must be after leg1.arrival")
        if leg2["departure"] <= now_dt:
            errors.append("leg2.departure has already passed")
        if leg2["departure"] > now_dt + MAX_AHEAD:
            errors.append("leg2.departure must be within the next 3 days")
        if leg2["arrival"] and leg2["arrival"] > now_dt + 2 * MAX_AHEAD:
            errors.append("leg2.arrival is too far ahead")
    if errors:
        raise ValidationError(errors)

    def stored(parsed):
        return {**parsed, "departure": parsed["departure"].isoformat(),
                "arrival": parsed["arrival"].isoformat()}

    return {
        "trip_id": secrets.token_hex(8),
        "transfer_station": station,
        "transfer_mode": mode,
        "leg1": stored(leg1),
        "leg2": stored(leg2),
        "scenario": scenario,
        "speed": speed,
        "created_at": now,
        "expires_at": int(leg2["arrival"].timestamp()) + KEEP_AFTER_TRIP_S,
        "active": True,
        "version": 1,
        "state": None,
        "last_delay": None,
        "last_update_ts": None,
        "arrived": False,
        "notified_state": risk.SAFE,
        "last_alert_ts": None,
        "alerts_sent": 0,
        "pending_alert": None,
        "history": [],
    }


# ---------------------------------------------------------------- evaluation


def trip_clock(trip: dict, now: int) -> int:
    return trip["created_at"] + (now - trip["created_at"]) * trip["speed"]


def evaluate(trip: dict, provider: TrainProvider, now: int) -> tuple[dict, risk.Assessment]:
    """Fetch train data and run the risk logic. Returns (changed fields, assessment)."""
    clock_ts = trip_clock(trip, now)
    leg1_arrival, leg2_departure = _parse(trip["leg1"]["arrival"]), _parse(trip["leg2"]["departure"])
    clock = _dt(clock_ts).astimezone(leg1_arrival.tzinfo)
    transfer = transfer_time(trip["transfer_station"], trip["transfer_mode"])
    query = TripQuery(
        train1=trip["leg1"]["train"],
        leg1_arrival=leg1_arrival,
        station=trip["transfer_station"],
        leg2_departure=leg2_departure,
        leg2_arrival=_parse(trip["leg2"]["arrival"]),
        destination=trip["leg2"]["station"],
        started_at=_dt(trip["created_at"]),
        scenario=trip["scenario"],
    )

    known = None
    if trip["last_update_ts"] is not None:
        known = risk.TrainUpdate(trip["last_delay"], _dt(trip["last_update_ts"]), trip["arrived"])
    try:
        incoming = provider.get_update(query, clock)
    except Exception:
        log("provider_update_failed", level="WARNING", trip_id=trip["trip_id"])
        incoming = None
    update = risk.merge_update(known, incoming, clock)

    result = risk.assess(
        leg1_departure=_parse(trip["leg1"]["departure"]),
        leg1_arrival=leg1_arrival,
        leg2_departure=leg2_departure,
        transfer=transfer,
        update=update,
        now=clock,
        previous_state=trip["state"],
    )

    changes = {
        "state": result.state,
        "confidence": result.confidence,
        "reason": result.reason,
        "slack_best": result.slack_best,
        "slack_typical": result.slack_typical,
        "slack_worst": result.slack_worst,
        "est_arrival": result.est_arrival.isoformat(),
        "data_status": result.data_status,
        "last_delay": update.delay_min if update else None,
        "last_update_ts": int(update.ts.timestamp()) if update else None,
        "arrived": update.arrived if update else False,
        "checked_at": clock_ts,
        "active": clock < leg2_departure + CLOSE_AFTER_DEPARTURE,
        "history": (trip["history"] + [{
            "t": clock_ts, "state": result.state, "best": result.slack_best,
            "typical": result.slack_typical, "worst": result.slack_worst,
        }])[-HISTORY_LIMIT:],
    }
    try:
        options = risk.select_alternatives(
            provider.next_services(query), leg2_departure=leg2_departure,
            est_arrival=result.est_arrival, transfer=transfer, now=clock,
        )
        changes["alternatives"] = [{
            "train": s.train,
            "departure": s.departure.isoformat(),
            "arrival": s.arrival.isoformat() if s.arrival else None,
        } for s in options]
    except Exception:  # keep showing the previous list rather than losing the check
        log("provider_services_failed", level="WARNING", trip_id=trip["trip_id"])
        changes["alternatives"] = trip.get("alternatives", [])
    return changes, result


# -------------------------------------------------------------------- output

_PUBLIC = (
    "trip_id", "state", "confidence", "reason", "slack_best", "slack_typical", "slack_worst",
    "alternatives", "est_arrival", "last_delay", "arrived", "data_status", "leg1", "leg2",
    "transfer_station", "transfer_mode", "scenario", "speed", "active", "alerts_sent", "history",
)


def public_view(trip: dict) -> dict:
    tz = _parse(trip["leg1"]["arrival"]).tzinfo
    iso = lambda ts: None if ts is None else _dt(ts).astimezone(tz).isoformat()
    t = transfer_time(trip["transfer_station"], trip["transfer_mode"])
    return {
        **{key: trip.get(key) for key in _PUBLIC},
        "transfer_station_name": station_name(trip["transfer_station"]),
        "transfer_minutes": {"min": t.min, "typical": t.typical, "max": t.max},
        "buffer_min": risk.DEFAULT_CONFIG.buffer_min,
        "created_at": iso(trip["created_at"]),
        "checked_at": iso(trip["checked_at"]),
        "last_update_at": iso(trip["last_update_ts"]),
        "last_alert_at": iso(trip["last_alert_ts"]),
    }


_SUBJECTS = {
    risk.AT_RISK: "Connection AT RISK",
    risk.MISSED: "Connection likely MISSED",
    "IMPROVED": "Connection improved, still at risk",
    "RECOVERED": "Connection back on track",
}


def alert_message(kind: str, trip: dict) -> tuple[str, str]:
    """SNS subject and body. `trip` must already include the evaluated fields."""
    station = station_name(trip["transfer_station"])
    subject = f"Fog Mode: {_SUBJECTS[kind]} at {station}".encode("ascii", "replace").decode()[:99]
    lines = [
        trip["reason"],
        "",
        f"Train 1: {trip['leg1']['train']}, now expected {_hhmm(trip['est_arrival'])}"
        f" (timetable {_hhmm(trip['leg1']['arrival'])})",
        f"Train 2: {trip['leg2']['train']}, leaves {_hhmm(trip['leg2']['departure'])}",
        f"Slack: {trip['slack_typical']} min typical"
        f" ({trip['slack_worst']} worst, {trip['slack_best']} best)",
        f"Confidence: {trip['confidence']}",
    ]
    if kind != "RECOVERED":
        lines += ["", f"Next from {station} to {trip['leg2']['station']}:"]
        lines += [f"  {_hhmm(a['departure'])}  {a['train']}" for a in trip["alternatives"]] or [
            "  No later service found. Ask station staff about options."
        ]
    lines += ["", f"Trip {trip['trip_id']}. Train data is simulated (scenario: {trip['scenario']})."]
    return subject, "\n".join(lines)


def _dt(ts: int) -> datetime:
    return datetime.fromtimestamp(ts, timezone.utc)


def _parse(value: str) -> datetime:
    return datetime.fromisoformat(value)


def _hhmm(value: str) -> str:
    return _parse(value).strftime("%H:%M")
