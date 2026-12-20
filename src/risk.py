"""Fog Mode's decision logic: is this connection at risk, and should we alert?

Pure functions only: no AWS imports, no clock reads, no I/O. Every input,
including "now", is passed in, so any decision can be replayed in a test.

The pipeline for one check is:

    merge_update()        keep the most trustworthy report of train 1's delay
    assess()              slack range -> raw state -> hysteresis -> reason
    decide_alert()        does this state need a message right now?
    select_alternatives() which later services could the traveller still catch?

Slack is floored to whole minutes. Thresholds are whole minutes too, so
flooring never changes a comparison, and the number on screen always agrees
with the state beside it.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Iterable, Optional

SAFE = "SAFE"
AT_RISK = "AT_RISK"
MISSED = "MISSED"
SEVERITY = {SAFE: 0, AT_RISK: 1, MISSED: 2}

HIGH, MEDIUM, LOW = "HIGH", "MEDIUM", "LOW"
FRESH, STALE, MISSING = "FRESH", "STALE", "MISSING"


@dataclass(frozen=True)
class RiskConfig:
    buffer_min: int = 5  # worst-case slack needed to call a connection SAFE
    stale_after_min: int = 10  # the "N" after which an update is stale
    growth_per_min: float = 0.5  # extra uncertainty per minute beyond N
    max_uncertainty_min: int = 30  # ceiling on that extra uncertainty
    missing_uncertainty_min: int = 10  # starting uncertainty with no data at all
    hysteresis_min: int = 3  # extra slack needed before a state may improve
    cooldown_min: int = 15  # minimum wait before a non-escalating alert
    future_tolerance_min: int = 2  # clock skew allowed on update timestamps
    min_plausible_delay: int = -30
    max_plausible_delay: int = 24 * 60


DEFAULT_CONFIG = RiskConfig()


@dataclass(frozen=True)
class TransferTime:
    """Minutes needed to get from train 1 to train 2."""

    min: int
    typical: int
    max: int

    def __post_init__(self):
        if not 0 <= self.min <= self.typical <= self.max:
            raise ValueError("transfer times must satisfy 0 <= min <= typical <= max")


@dataclass(frozen=True)
class TrainUpdate:
    """One report about train 1, as of `ts`."""

    delay_min: int
    ts: datetime
    arrived: bool = False  # True once the train is confirmed at the transfer station


@dataclass(frozen=True)
class Service:
    train: str
    departure: datetime
    arrival: Optional[datetime] = None


@dataclass(frozen=True)
class Assessment:
    state: str
    raw_state: str  # what the thresholds alone say, before hysteresis
    confidence: str
    reason: str
    slack_best: int
    slack_typical: int
    slack_worst: int
    est_arrival: datetime
    uncertainty_min: float
    data_status: str
    departed: bool


@dataclass(frozen=True)
class AlertDecision:
    send: bool
    kind: Optional[str]  # AT_RISK, MISSED, IMPROVED or RECOVERED
    why: str


def _minutes(delta: timedelta) -> float:
    return delta.total_seconds() / 60


# --------------------------------------------------------------------------
# 1. Patchy data
# --------------------------------------------------------------------------


def merge_update(
    known: Optional[TrainUpdate],
    incoming: Optional[TrainUpdate],
    now: datetime,
    cfg: RiskConfig = DEFAULT_CONFIG,
) -> Optional[TrainUpdate]:
    """Choose between what we already knew and a newly received report.

    Newest timestamp wins, so late-arriving old reports are ignored. Two
    reports with the same timestamp contradict each other: a confirmed arrival
    wins, otherwise the larger delay does. Implausible or future-dated reports
    are dropped.
    """
    if incoming is None:
        return known
    if not cfg.min_plausible_delay <= incoming.delay_min <= cfg.max_plausible_delay:
        return known
    if _minutes(incoming.ts - now) > cfg.future_tolerance_min:
        return known
    if known is None or incoming.ts > known.ts:
        return incoming
    if incoming.ts == known.ts:
        return max(known, incoming, key=lambda u: (u.arrived, u.delay_min))
    return known


def _data_status(update: Optional[TrainUpdate], now: datetime, cfg: RiskConfig) -> str:
    if update is None:
        return MISSING
    if update.arrived:  # an arrival is a fact; it does not go out of date
        return FRESH
    return STALE if _minutes(now - update.ts) > cfg.stale_after_min else FRESH


def _uncertainty(
    update: Optional[TrainUpdate],
    est_arrival: datetime,
    leg1_departure: datetime,
    now: datetime,
    cfg: RiskConfig,
) -> float:
    """Minutes by which train 1 could plausibly be later than est_arrival.

    One-sided on purpose: fog delays tend to grow, so silence makes the worst
    case worse but never makes the best case better.
    """
    if update is None:
        # The longer a train has been running unseen, the less we know.
        silent = max(0.0, _minutes(now - leg1_departure))
        extra = cfg.missing_uncertainty_min + silent * cfg.growth_per_min
    elif update.arrived:
        return 0.0
    else:
        overdue = max(0.0, _minutes(now - update.ts) - cfg.stale_after_min)
        extra = overdue * cfg.growth_per_min
        # Contradiction: "still running" reported after its own predicted
        # arrival. The delay must be understated by at least this much.
        extra += max(0.0, _minutes(update.ts - est_arrival))
    return min(extra, float(cfg.max_uncertainty_min))


# --------------------------------------------------------------------------
# 2. State
# --------------------------------------------------------------------------


def classify(slack_typical: int, slack_worst: int, fresh: bool, buffer_min: int) -> str:
    """The raw state. Covers every case, because slack_worst <= slack_typical."""
    if slack_worst >= buffer_min:
        return SAFE
    if slack_typical < 0 and fresh:
        return MISSED
    return AT_RISK  # thin margin, or it looks missed but the data is too old to say so


def apply_hysteresis(
    previous: Optional[str],
    raw: str,
    slack_typical: int,
    slack_worst: int,
    fresh: bool,
    departed: bool,
    cfg: RiskConfig,
) -> str:
    """Get worse immediately; get better only on fresh data and a clear margin."""
    if previous is None or previous == raw:
        return raw
    if departed:
        # Train 2 has gone. Only hard evidence of a miss may change the record.
        return MISSED if raw == MISSED else previous
    if SEVERITY[raw] > SEVERITY[previous]:
        return raw
    if not fresh:
        return previous
    if slack_worst >= cfg.buffer_min + cfg.hysteresis_min:
        return SAFE
    if previous == MISSED and slack_typical >= cfg.hysteresis_min:
        return AT_RISK
    return previous


def _confidence(
    state: str, raw: str, best: int, worst: int, status: str, age: Optional[float], cfg: RiskConfig
) -> str:
    if status == MISSING:
        return LOW
    if status == STALE:
        return LOW if age > 2 * cfg.stale_after_min else MEDIUM
    if state != raw:  # being held by hysteresis, so evidence is mixed
        return MEDIUM
    if state == SAFE and worst >= cfg.buffer_min + cfg.hysteresis_min:
        return HIGH
    if state == MISSED and best < 0:
        return HIGH
    return MEDIUM


def _late(delay: int) -> str:
    if delay > 0:
        return f"{delay} min late"
    if delay < 0:
        return f"{-delay} min early"
    return "on time"


def _reason(
    state: str,
    raw: str,
    typical: int,
    worst: int,
    update: Optional[TrainUpdate],
    status: str,
    age: Optional[float],
    departed: bool,
) -> str:
    if status == MISSING:
        lead = "No live updates for train 1 yet"
    elif update.arrived:
        lead = f"Train 1 has arrived, {_late(update.delay_min)}"
    elif status == STALE:
        lead = f"Train 1 was {_late(update.delay_min)}, but that update is {int(age)} min old"
    else:
        lead = f"Train 1 is running {_late(update.delay_min)}"

    if departed and state != MISSED:
        return f"{lead}; train 2's departure time has passed, so this is the last known status."
    if state == MISSED:
        if raw != MISSED:
            return f"{lead}; it looked missed at the last check and nothing solid has changed that."
        return f"{lead}, so a typical platform change gets you there {-typical} min after train 2 leaves."
    if state == SAFE:
        return f"{lead}; even the worst case leaves {worst} min to spare."
    if raw == SAFE:
        return f"{lead}; the margin is recovering, but not by enough to call it safe yet."
    if typical < 0:
        return f"{lead}; it looks like a miss, but we need a newer update to be sure."
    if worst < 0:
        return f"{lead}; a typical change leaves {typical} min, but the worst case misses by {-worst} min."
    return f"{lead}; a typical change leaves {typical} min, but the worst case leaves only {worst} min."


def assess(
    *,
    leg1_departure: datetime,
    leg1_arrival: datetime,
    leg2_departure: datetime,
    transfer: TransferTime,
    update: Optional[TrainUpdate],
    now: datetime,
    previous_state: Optional[str] = None,
    cfg: RiskConfig = DEFAULT_CONFIG,
) -> Assessment:
    delay = update.delay_min if update else 0
    est_arrival = leg1_arrival + timedelta(minutes=delay)
    status = _data_status(update, now, cfg)
    fresh = status == FRESH
    age = max(0.0, _minutes(now - update.ts)) if update else None
    uncertainty = _uncertainty(update, est_arrival, leg1_departure, now, cfg)

    gap = _minutes(leg2_departure - est_arrival)
    best = math.floor(gap - transfer.min)
    typical = math.floor(gap - transfer.typical)
    worst = math.floor(gap - transfer.max - uncertainty)

    departed = now >= leg2_departure
    raw = classify(typical, worst, fresh, cfg.buffer_min)
    state = apply_hysteresis(previous_state, raw, typical, worst, fresh, departed, cfg)

    return Assessment(
        state=state,
        raw_state=raw,
        confidence=_confidence(state, raw, best, worst, status, age, cfg),
        reason=_reason(state, raw, typical, worst, update, status, age, departed),
        slack_best=best,
        slack_typical=typical,
        slack_worst=worst,
        est_arrival=est_arrival,
        uncertainty_min=uncertainty,
        data_status=status,
        departed=departed,
    )


# --------------------------------------------------------------------------
# 3. Alerting
# --------------------------------------------------------------------------


def decide_alert(
    *,
    state: str,
    notified_state: str,
    last_alert_at: Optional[datetime],
    now: datetime,
    departed: bool = False,
    cfg: RiskConfig = DEFAULT_CONFIG,
) -> AlertDecision:
    """Compare the state with what the traveller was last told (initially SAFE).

    - Nothing changed since the last message: stay quiet.
    - Worse than the last message: send now. Waiting could cost them the train.
    - Better than the last message: send once the cooldown has passed. If the
      state slips back before then, they never hear about the wobble.

    So the same kind of alert can never repeat within one cooldown: between two
    identical alerts there is always an improvement, which had to wait it out.
    """
    if state == notified_state:
        return AlertDecision(False, None, "no change since last alert")

    if SEVERITY[state] > SEVERITY[notified_state]:
        if departed and state != MISSED:
            return AlertDecision(False, None, "train 2 already departed")
        return AlertDecision(True, state, "escalation")

    if departed:
        return AlertDecision(False, None, "train 2 already departed")
    if last_alert_at is not None and _minutes(now - last_alert_at) < cfg.cooldown_min:
        return AlertDecision(False, None, "improvement held by cooldown")
    return AlertDecision(True, "RECOVERED" if state == SAFE else "IMPROVED", "improvement")


# --------------------------------------------------------------------------
# 4. Alternatives
# --------------------------------------------------------------------------


def select_alternatives(
    services: Iterable[Service],
    *,
    leg2_departure: datetime,
    est_arrival: datetime,
    transfer: TransferTime,
    now: datetime,
    limit: int = 2,
) -> list[Service]:
    """The next services after the booked one that a typical change still makes."""
    ready = est_arrival + timedelta(minutes=transfer.typical)
    usable = [
        s for s in services
        if s.departure > leg2_departure and s.departure >= ready and s.departure > now
    ]
    return sorted(usable, key=lambda s: s.departure)[:limit]
