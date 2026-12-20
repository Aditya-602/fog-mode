from datetime import datetime, timedelta, timezone

import pytest

from providers import SCENARIOS, RealProvider, SimulatedProvider, TripQuery

T0 = datetime(2026, 12, 20, 9, 0, tzinfo=timezone.utc)
sim = SimulatedProvider()


def at(m):
    return T0 + timedelta(minutes=m)


def trip(scenario, due=60):
    return TripQuery("T1", at(due), "CNB", at(due + 28), at(due + 160), "Prayagraj", T0, scenario)


def delays(scenario, minutes):
    return [sim.get_update(trip(scenario), at(m)).delay_min for m in minutes]


def test_fog_grows_from_0_to_25_without_ever_shrinking():
    series = delays("fog_buildup", range(0, 60))
    assert series[0] == 0 and series[-1] == 25 and series == sorted(series)


def test_patchy_updates_go_silent_then_resume():
    t = trip("patchy_updates")
    assert {sim.get_update(t, at(m)).ts for m in range(8, 38)} == {at(6)}
    assert sim.get_update(t, at(38)).ts == at(38)


def test_sudden_recovery():
    assert delays("sudden_recovery", (20, 34, 36)) == [15, 15, 1]


def test_arrival_is_reported_once_the_delayed_train_is_in():
    t = trip("fog_buildup")
    assert not sim.get_update(t, at(84)).arrived
    assert sim.get_update(t, at(86)).arrived


def test_delay_is_frozen_after_arrival():
    t = trip("fog_buildup", due=4)  # arrives before the fog builds
    late = sim.get_update(t, at(50))
    assert late.arrived and late.delay_min == 0


def test_no_data_and_last_train():
    assert sim.get_update(trip("no_data"), at(30)) is None
    assert sim.next_services(trip("last_train")) == []


@pytest.mark.parametrize("name", SCENARIOS)
def test_every_scenario_is_deterministic(name):
    run = lambda: [SimulatedProvider().get_update(trip(name), at(m)) for m in range(0, 120)]
    assert run() == run()


def test_real_provider_is_an_explicit_stub():
    with pytest.raises(NotImplementedError):
        RealProvider().get_update(trip("clear"), T0)
