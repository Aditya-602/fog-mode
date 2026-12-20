"""Platform-change times per station, in minutes (min, typical, max).

ASSUMPTIONS, not measurements: estimated from station size and whether the
change needs a footbridge. Replace them with surveyed values before real use.
"""

from risk import TransferTime

SAME_PLATFORM = "same_platform"
FOOTBRIDGE = "footbridge"
MODES = (SAME_PLATFORM, FOOTBRIDGE)

STATIONS = {
    "NDLS": ("New Delhi", {SAME_PLATFORM: (2, 5, 10), FOOTBRIDGE: (7, 14, 25)}),
    "CNB": ("Kanpur Central", {SAME_PLATFORM: (2, 4, 8), FOOTBRIDGE: (5, 10, 18)}),
    "LKO": ("Lucknow Charbagh", {SAME_PLATFORM: (2, 4, 8), FOOTBRIDGE: (5, 10, 18)}),
    "DDU": ("Pt. Deen Dayal Upadhyaya Jn", {SAME_PLATFORM: (2, 4, 8), FOOTBRIDGE: (6, 11, 20)}),
    "PNBE": ("Patna Jn", {SAME_PLATFORM: (2, 4, 9), FOOTBRIDGE: (5, 11, 20)}),
    "AGC": ("Agra Cantt", {SAME_PLATFORM: (2, 3, 6), FOOTBRIDGE: (4, 8, 14)}),
    "UMB": ("Ambala Cantt", {SAME_PLATFORM: (2, 3, 6), FOOTBRIDGE: (4, 8, 15)}),
}

# Any station not in the table gets deliberately cautious values.
DEFAULT = {SAME_PLATFORM: (2, 5, 10), FOOTBRIDGE: (5, 12, 22)}


def transfer_time(station: str, mode: str) -> TransferTime:
    times = STATIONS[station][1] if station in STATIONS else DEFAULT
    return TransferTime(*times[mode])


def station_name(station: str) -> str:
    return STATIONS[station][0] if station in STATIONS else station
