"""Baseline trip: train 1 due 10:00, train 2 leaves 10:28, change 5/10/18 min.

With a delay of d on fresh data: best = 23-d, typical = 18-d, worst = 10-d.
So SAFE for d <= 5, AT_RISK for 6..18, MISSED for d >= 19.
"""

import ast
import random
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

import risk
from risk import (
    AT_RISK, DEFAULT_CONFIG, FRESH, HIGH, LOW, MEDIUM, MISSED, MISSING, SAFE, STALE,
    Service, TrainUpdate, TransferTime, assess, decide_alert, merge_update, select_alternatives,
)

T0 = datetime(2026, 12, 20, 9, 0, tzinfo=timezone.utc)
DEP1 = T0 - timedelta(hours=1)
ARR1 = T0 + timedelta(minutes=60)
DEP2 = ARR1 + timedelta(minutes=28)
TRANSFER = TransferTime(5, 10, 18)


def at(minute):
    return T0 + timedelta(minutes=minute)


def check(delay=0, now=0, age=0, prev=None, arrived=False, update="auto", **kw):
    if update == "auto":
        update = TrainUpdate(delay, at(now - age), arrived)
    args = dict(leg1_departure=DEP1, leg1_arrival=ARR1, leg2_departure=DEP2,
                transfer=TRANSFER, update=update, now=at(now), previous_state=prev)
    args.update(kw)
    return assess(**args)


class Traveller:
    """Runs successive checks, carrying state between them as the checker does."""

    def __init__(self):
        self.state, self.notified, self.last, self.alerts = None, SAFE, None, []

    def tick(self, minute, delay, age=0):
        a = check(delay, now=minute, age=age, prev=self.state)
        self.state = a.state
        d = decide_alert(state=a.state, notified_state=self.notified,
                         last_alert_at=self.last, now=at(minute), departed=a.departed)
        if d.send:
            self.notified, self.last = a.state, at(minute)
            self.alerts.append((minute, d.kind))
        return a


# ---------------------------------------------------------------- thresholds


@pytest.mark.parametrize("delay,state", [
    (0, SAFE), (5, SAFE), (6, AT_RISK), (18, AT_RISK), (19, MISSED), (60, MISSED),
])
def test_state_boundaries_on_fresh_data(delay, state):
    assert check(delay).state == state


def test_slack_arithmetic():
    a = check(7)
    assert (a.slack_best, a.slack_typical, a.slack_worst) == (16, 11, 3)
    assert a.est_arrival == ARR1 + timedelta(minutes=7)


def test_part_minutes_never_round_up_into_safety():
    a = check(5, leg2_departure=DEP2 - timedelta(seconds=1))
    assert a.slack_worst == 4 and a.state == AT_RISK


def test_confidence_levels():
    assert check(0).confidence == HIGH
    assert check(4).confidence == MEDIUM  # safe, but near the line
    assert check(19).confidence == MEDIUM  # a fast dash would still make it
    assert check(40).confidence == HIGH


# ------------------------------------------------------------ missing update


def test_missing_update_is_low_confidence_and_never_missed():
    a = check(update=None)
    assert a.data_status == MISSING and a.confidence == LOW
    assert a.state == AT_RISK
    assert "No live updates" in a.reason


def test_missing_update_never_says_missed_even_when_the_timetable_does():
    a = check(update=None, leg2_departure=ARR1 + timedelta(minutes=2))
    assert a.slack_typical < 0 and a.state == AT_RISK


def test_missing_update_with_generous_slack_stays_safe_before_departure():
    a = check(update=None, now=-120, leg2_departure=ARR1 + timedelta(minutes=60))
    assert a.state == SAFE and a.confidence == LOW


def test_silence_after_departure_grows_uncertainty_up_to_the_cap():
    widths = [check(update=None, now=m).uncertainty_min for m in (-60, -40, 0, 80)]
    assert widths == [10, 20, 30, 30]


# -------------------------------------------------------------- stale update


def test_stale_boundary_is_strictly_older_than_n():
    assert check(0, age=10).data_status == FRESH
    assert check(0, age=11).data_status == STALE


def test_stale_update_widens_only_the_worst_case():
    fresh, stale = check(3, age=0), check(3, age=20)
    assert (stale.slack_best, stale.slack_typical) == (fresh.slack_best, fresh.slack_typical)
    assert stale.slack_worst == fresh.slack_worst - 5
    assert fresh.state == SAFE and stale.state == AT_RISK


def test_stale_data_never_escalates_to_missed():
    assert check(25, age=0).state == MISSED
    a = check(25, age=11)
    assert a.slack_typical < 0 and a.state == AT_RISK
    assert "newer update" in a.reason


def test_stale_data_cannot_improve_a_state():
    assert check(0, age=11, prev=MISSED).state == MISSED
    assert check(0, age=11, prev=AT_RISK).state == AT_RISK


def test_confirmed_arrival_does_not_go_stale():
    a = check(2, now=80, age=18, arrived=True)
    assert a.data_status == FRESH and a.uncertainty_min == 0 and a.state == SAFE


# ------------------------------------------------------------ contradictions


def test_out_of_order_report_is_ignored():
    new, old = TrainUpdate(20, at(10)), TrainUpdate(0, at(5))
    assert merge_update(new, old, at(11)) == new
    assert merge_update(old, new, at(11)) == new


def test_same_timestamp_conflict_keeps_larger_delay():
    a, b = TrainUpdate(5, at(10)), TrainUpdate(12, at(10))
    assert merge_update(a, b, at(10)) == merge_update(b, a, at(10)) == b


@pytest.mark.parametrize("bad", [
    TrainUpdate(99999, at(10)), TrainUpdate(-500, at(10)), TrainUpdate(3, at(60)),
])
def test_implausible_reports_are_dropped(bad):
    known = TrainUpdate(5, at(1))
    assert merge_update(known, bad, at(10)) == known
    assert merge_update(None, bad, at(10)) is None


def test_a_failed_fetch_keeps_the_last_known_update():
    known = TrainUpdate(5, at(1))
    assert merge_update(known, None, at(10)) == known


def test_on_time_train_still_running_after_its_arrival_is_not_safe():
    a = check(0, now=70)  # "on time", yet not there 10 min after it was due
    assert a.uncertainty_min == 10 and a.state == AT_RISK


# ----------------------------------------------------------- delay shrinking


def test_delay_shrinking_sends_exactly_one_recovery():
    t = Traveller()
    for minute, delay in [(0, 0), (5, 10), (10, 12), (25, 1), (26, 1), (30, 0), (50, 0)]:
        t.tick(minute, delay)
    assert t.alerts == [(5, AT_RISK), (25, "RECOVERED")]


def test_recovery_inside_cooldown_is_delayed_not_lost():
    t = Traveller()
    for minute in range(0, 40):
        t.tick(minute, 12 if 5 <= minute < 8 else 0)
    assert t.state == SAFE
    assert t.alerts == [(5, AT_RISK), (20, "RECOVERED")]


def test_missed_can_improve_to_at_risk():
    t = Traveller()
    for minute, delay in [(0, 25), (20, 12), (21, 12)]:
        t.tick(minute, delay)
    assert t.alerts == [(0, MISSED), (20, "IMPROVED")]


# ------------------------------------------------------------------ flapping


def test_wobble_around_the_safe_threshold_alerts_once():
    t = Traveller()
    for minute in range(0, 50):
        t.tick(minute, 6 if minute % 2 else 4)
    assert t.state == AT_RISK
    assert t.alerts == [(1, AT_RISK)]


def test_wobble_around_the_missed_threshold_alerts_once():
    t = Traveller()
    for minute in range(0, 50):
        t.tick(minute, 19 if minute % 2 else 17)
    assert t.alerts == [(0, AT_RISK), (1, MISSED)]


def test_escalation_is_not_blocked_by_cooldown():
    t = Traveller()
    t.tick(0, 10)
    t.tick(2, 30)
    assert t.alerts == [(0, AT_RISK), (2, MISSED)]


def test_same_alert_never_repeats_within_cooldown_under_random_noise():
    for seed in range(300):
        rng, t = random.Random(seed), Traveller()
        for minute in range(0, 88):
            t.tick(minute, rng.randint(0, 30), age=rng.choice([0, 0, 5, 15, 40]))
        kinds = [k for _, k in t.alerts]
        assert all(a != b for a, b in zip(kinds, kinds[1:]))
        for kind in set(kinds):
            times = [m for m, k in t.alerts if k == kind]
            assert all(b - a >= DEFAULT_CONFIG.cooldown_min for a, b in zip(times, times[1:])), seed


# ------------------------------------------------------------- alternatives


def pick(services, est_arrival=ARR1, now=T0):
    return select_alternatives(services, leg2_departure=DEP2, est_arrival=est_arrival,
                               transfer=TRANSFER, now=now)


def test_no_alternatives_available():
    assert pick([]) == []
    assert pick([Service("earlier", DEP2 - timedelta(minutes=5)), Service("booked", DEP2)]) == []


def test_alternatives_are_the_next_two_in_order():
    s = [Service(n, DEP2 + timedelta(minutes=m)) for n, m in [("c", 90), ("a", 20), ("b", 50)]]
    assert [x.train for x in pick(s)] == ["a", "b"]


def test_alternatives_skip_trains_you_could_not_reach():
    s = [Service(n, DEP2 + timedelta(minutes=m)) for n, m in [("a", 20), ("b", 50), ("c", 90)]]
    assert [x.train for x in pick(s, est_arrival=ARR1 + timedelta(minutes=45))] == ["b", "c"]
    assert [x.train for x in pick(s, now=DEP2 + timedelta(minutes=60))] == ["c"]


# -------------------------------------------------- leg 2 already departed


def test_after_departure_a_safe_trip_is_not_downgraded_by_silence():
    a = check(0, now=95, age=40, prev=SAFE)
    assert a.departed and a.state == SAFE
    assert "departure time has passed" in a.reason


def test_after_departure_fresh_evidence_still_records_a_miss():
    a = check(45, now=90, prev=AT_RISK)
    assert a.departed and a.state == MISSED
    d = decide_alert(state=a.state, notified_state=AT_RISK, last_alert_at=at(80),
                     now=at(90), departed=True)
    assert d.send and d.kind == MISSED


@pytest.mark.parametrize("state,notified", [(AT_RISK, SAFE), (SAFE, AT_RISK), (AT_RISK, MISSED)])
def test_after_departure_no_other_alerts_are_sent(state, notified):
    assert not decide_alert(state=state, notified_state=notified, last_alert_at=None,
                            now=at(90), departed=True).send


# ------------------------------------------------------------------- purity


def test_risk_module_is_pure():
    tree = ast.parse(Path(risk.__file__).read_text())
    imported = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imported |= {n.name.split(".")[0] for n in node.names}
        elif isinstance(node, ast.ImportFrom):
            imported.add(node.module.split(".")[0])
    assert imported <= {"__future__", "math", "dataclasses", "datetime", "typing"}
