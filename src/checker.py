"""Scheduled checker: re-evaluates every active trip and sends alerts.

To alert at most once even when runs overlap, a run first *claims* the alert in
the same conditional write that stores the new state. Only the run whose write
succeeds may publish. If it dies before finishing, the claim expires and a
later run takes over, so an alert is not lost either.
"""

from __future__ import annotations

import os
import time
from collections import Counter
from datetime import datetime, timezone

import boto3

import risk
from log import log
from providers import get_provider
from store import TripStore
from trips import alert_message, evaluate, trip_clock

# Longer than the Lambda timeout (30 s), so an expired claim has no live owner.
CLAIM_SECONDS = 45

_deps = None


def handler(event, context):
    global _deps
    if _deps is None:
        sns, topic = boto3.client("sns"), os.environ["TOPIC_ARN"]
        _deps = (
            TripStore(os.environ["TABLE_NAME"]),
            get_provider(os.environ.get("TRAIN_PROVIDER", "simulated")),
            lambda subject, body: sns.publish(TopicArn=topic, Subject=subject, Message=body)["MessageId"],
        )
    return run(*_deps, now=int(time.time()))


def run(store, provider, publish, now: int) -> dict:
    outcomes = Counter()
    for trip in store.active():
        try:
            outcomes[check_trip(trip, store, provider, publish, now)] += 1
        except Exception:  # one bad trip must not stop the others
            outcomes["error"] += 1
            log("trip_check_failed", level="ERROR", trip_id=trip.get("trip_id"))
    log("checker_run", **outcomes)
    return dict(outcomes)


def check_trip(trip: dict, store, provider, publish, now: int) -> str:
    trip_id, pending = trip["trip_id"], trip["pending_alert"]
    if pending:
        if now - pending["claimed_at"] < CLAIM_SECONDS:
            return "in_flight"
        # The claiming run died before confirming. Undo its claim and decide again.
        log("claim_expired", level="WARNING", trip_id=trip_id, kind=pending["kind"])
        trip = {**trip, "notified_state": pending["previous_state"],
                "last_alert_ts": pending["previous_alert_ts"]}

    changes, result = evaluate(trip, provider, now)
    clock, last_alert = trip_clock(trip, now), trip["last_alert_ts"]
    decision = risk.decide_alert(
        state=result.state,
        notified_state=trip["notified_state"],
        last_alert_at=None if last_alert is None else _dt(last_alert),
        now=_dt(clock),
        departed=result.departed,
    )
    changes.update(
        notified_state=trip["notified_state"], last_alert_ts=last_alert, pending_alert=None
    )
    if decision.send:
        changes.update(
            notified_state=result.state,
            last_alert_ts=clock,
            active=True,  # stay visible to the next run until the alert is confirmed
            pending_alert={
                "kind": decision.kind,
                "claimed_at": now,
                "previous_state": trip["notified_state"],
                "previous_alert_ts": last_alert,
            },
        )

    if not store.update(trip_id, trip["version"], changes):
        log("lost_race", trip_id=trip_id)
        return "lost_race"

    log(
        "trip_checked", trip_id=trip_id, previous_state=trip["state"], state=result.state,
        raw_state=result.raw_state, confidence=result.confidence, slack_best=result.slack_best,
        slack_typical=result.slack_typical, slack_worst=result.slack_worst,
        delay_min=changes["last_delay"], data_status=result.data_status,
        alert=decision.kind, alert_reason=decision.why,
    )
    if not decision.send:
        return "checked"

    subject, body = alert_message(decision.kind, {**trip, **changes})
    message_id = publish(subject, body)
    log("alert_published", trip_id=trip_id, kind=decision.kind, message_id=message_id)
    if not store.update(trip_id, trip["version"] + 1,
                        {"pending_alert": None, "alerts_sent": trip["alerts_sent"] + 1}):
        log("confirm_failed", level="ERROR", trip_id=trip_id)
    return "alerted"


def _dt(ts: int):
    return datetime.fromtimestamp(ts, timezone.utc)
