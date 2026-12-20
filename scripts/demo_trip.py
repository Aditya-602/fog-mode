#!/usr/bin/env python3
"""Print a demo trip as JSON, with times relative to now. Standard library only.

    python3 scripts/demo_trip.py [scenario] [speed]
    python3 scripts/demo_trip.py fog_buildup 10 | curl -s "$URL/trips" -H 'content-type: application/json' -d @-
"""
import json
import sys
from datetime import datetime, timedelta

scenario = sys.argv[1] if len(sys.argv) > 1 else "fog_buildup"
speed = int(sys.argv[2]) if len(sys.argv) > 2 else 10
now = datetime.now().astimezone().replace(microsecond=0)


def at(minutes):
    return (now + timedelta(minutes=minutes)).isoformat()


print(json.dumps({
    "transfer_station": "CNB",
    "transfer_mode": "footbridge",
    "leg1": {"train": "Demo Fog Express", "station": "New Delhi",
             "departure": at(-240), "arrival": at(60)},
    "leg2": {"train": "Demo Ganga Link", "station": "Prayagraj",
             "departure": at(88), "arrival": at(220)},
    "scenario": scenario,
    "speed": speed,
}))
