"""Where train information comes from.

The checker depends only on TrainProvider, so a real feed can replace the
simulator without touching the risk logic.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Optional, Protocol

from risk import Service, TrainUpdate


@dataclass(frozen=True)
class TripQuery:
    """What a provider needs to know about a trip."""

    train1: str
    leg1_arrival: datetime
    station: str
    leg2_departure: datetime
    leg2_arrival: datetime
    destination: str
    started_at: datetime  # when tracking began
    scenario: str


class TrainProvider(Protocol):
    def get_update(self, trip: TripQuery, now: datetime) -> Optional[TrainUpdate]:
        """Latest report about train 1, or None if there isn't one. May raise."""

    def next_services(self, trip: TripQuery) -> list[Service]:
        """Services leaving the transfer station for the destination after train 2."""


@dataclass(frozen=True)
class Scenario:
    description: str
    # (minutes since tracking began, delay in minutes); linear in between.
    delays: tuple = ((0, 0),)
    gaps: tuple = ()  # [start, end) periods in which no reports get through
    silent: bool = False
    alternatives: tuple = (35, 80, 150)  # minutes after train 2


_FOG = ((0, 0), (5, 0), (35, 25))

SCENARIOS = {
    "fog_buildup": Scenario("Fog thickens: delay grows from 0 to 25 min", _FOG),
    "patchy_updates": Scenario("Same fog, but updates stop for 30 min", _FOG, gaps=((8, 38),)),
    "sudden_recovery": Scenario(
        "Delay reaches 15 min, then the fog lifts", ((0, 0), (5, 0), (20, 15), (34, 15), (36, 1))
    ),
    "wobble": Scenario(
        "Delay estimate bounces between 4 and 7 min",
        ((0, 4),) + tuple((m, 7 if (m // 4) % 2 else 4) for m in range(4, 400, 4)),
    ),
    "no_data": Scenario("No updates ever arrive", silent=True),
    "last_train": Scenario("Fog thickens and there is no later service", _FOG, alternatives=()),
    "clear": Scenario("Clear weather, on time"),
}


class SimulatedProvider:
    """Deterministic: the same trip and the same `now` always give the same answer."""

    REPORT_EVERY_MIN = 2

    def get_update(self, trip: TripQuery, now: datetime) -> Optional[TrainUpdate]:
        sc = SCENARIOS[trip.scenario]
        elapsed = int((now - trip.started_at).total_seconds() // 60)
        if sc.silent or elapsed < 0:
            return None

        minute = elapsed - elapsed % self.REPORT_EVERY_MIN
        while any(start <= minute < end for start, end in sc.gaps):
            minute -= self.REPORT_EVERY_MIN
        if minute < 0:
            return None

        arrival = self._arrival_minute(sc, trip, minute)
        at_minute = minute if arrival is None else arrival
        return TrainUpdate(
            delay_min=self._delay(sc, at_minute),
            ts=trip.started_at + timedelta(minutes=minute),
            arrived=arrival is not None,
        )

    def next_services(self, trip: TripQuery) -> list[Service]:
        duration = trip.leg2_arrival - trip.leg2_departure
        services = []
        for i, offset in enumerate(SCENARIOS[trip.scenario].alternatives):
            departure = trip.leg2_departure + timedelta(minutes=offset)
            services.append(Service(f"Simulated service {'ABCDEF'[i]}", departure, departure + duration))
        return services

    def _arrival_minute(self, sc: Scenario, trip: TripQuery, upto: int) -> Optional[int]:
        """First report at which train 1 is in. Its delay is fixed from then on."""
        due = (trip.leg1_arrival - trip.started_at).total_seconds() / 60
        for m in range(0, upto + 1, self.REPORT_EVERY_MIN):
            if m >= due + self._delay(sc, m):
                return m
        return None

    @staticmethod
    def _delay(sc: Scenario, minute: int) -> int:
        points = sc.delays
        if minute <= points[0][0]:
            return points[0][1]
        for (m0, d0), (m1, d1) in zip(points, points[1:]):
            if minute <= m1:
                return round(d0 + (d1 - d0) * (minute - m0) / (m1 - m0))
        return points[-1][1]


class RealProvider:
    """Stub for a live feed. Not implemented; selecting it raises.

    To implement it:
      get_update     call the operator's running-status API for `trip.train1`,
                     read the delay at `trip.station`, and return
                     TrainUpdate(delay_min, ts, arrived). `ts` MUST be the time
                     the operator observed the train, not the time of the call:
                     staleness detection depends on it. Return None when there
                     is no report. Use a short timeout (about 3 s) and let
                     errors raise; the checker then keeps the last known update.
      next_services  call the "trains between stations" API for
                     (trip.station, trip.destination) after trip.leg2_departure.

    Keep the API key in SSM Parameter Store or Secrets Manager, never in the
    template, and grant only the checker and API roles read access to it.
    Real trips must also run at speed 1.
    """

    def get_update(self, trip: TripQuery, now: datetime) -> Optional[TrainUpdate]:
        raise NotImplementedError("RealProvider is a documented stub")

    def next_services(self, trip: TripQuery) -> list[Service]:
        raise NotImplementedError("RealProvider is a documented stub")


def get_provider(name: str = "simulated") -> TrainProvider:
    return {"simulated": SimulatedProvider, "real": RealProvider}[name]()
