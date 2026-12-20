"""API and checker against an in-memory DynamoDB (moto), driven minute by minute."""

import base64
import gzip
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

import boto3
import pytest
from moto import mock_aws

import api
import checker
from providers import SimulatedProvider
from store import TripStore

FRONTEND = Path(__file__).resolve().parents[1] / "frontend"
T0 = 1_797_750_000  # a fixed real-time start
IST = timezone(timedelta(hours=5, minutes=30))


def iso(minute):
    return datetime.fromtimestamp(T0 + minute * 60, IST).isoformat()


def payload(**over):
    body = {
        "transfer_station": "CNB", "transfer_mode": "footbridge",
        "leg1": {"train": "Fog Express", "station": "New Delhi", "departure": iso(-240), "arrival": iso(60)},
        "leg2": {"train": "Ganga Link", "station": "Prayagraj", "departure": iso(88), "arrival": iso(220)},
        "scenario": "fog_buildup", "speed": 1,
    }
    return {**body, **over}


class App:
    def __init__(self, store):
        self.store, self.provider, self.sent = store, SimulatedProvider(), []

    def publish(self, subject, body):
        self.sent.append((subject, body))
        return f"msg-{len(self.sent)}"

    def request(self, method, path, body=None, now=T0, **event):
        event = {"body": json.dumps(body) if body is not None else None, **event}
        r = api.route(method, path, event, self.store, self.provider, now)
        return r["statusCode"], json.loads(r["body"])

    def create(self, **over):
        status, trip = self.request("POST", "/trips", payload(**over))
        assert status == 201
        return trip["trip_id"]

    def tick(self, seconds, publish=None):
        return checker.run(self.store, self.provider, publish or self.publish, T0 + seconds)

    def run_minutes(self, minutes):
        for m in minutes:
            self.tick(m * 60)

    def kinds(self):
        return [s.split("Connection ")[1].split(" at Kanpur")[0] for s, _ in self.sent]


@pytest.fixture
def app():
    with mock_aws():
        db = boto3.resource("dynamodb")
        db.create_table(
            TableName="trips-test", BillingMode="PAY_PER_REQUEST",
            KeySchema=[{"AttributeName": "trip_id", "KeyType": "HASH"}],
            AttributeDefinitions=[{"AttributeName": "trip_id", "AttributeType": "S"}],
        )
        yield App(TripStore("trips-test", db))


# --------------------------------------------------------------------- API


def test_create_then_get(app):
    trip_id = app.create()
    status, trip = app.request("GET", f"/trips/{trip_id}")
    assert status == 200
    assert (trip["state"], trip["confidence"], trip["slack_typical"]) == ("SAFE", "HIGH", 18)
    assert [a["departure"] for a in trip["alternatives"]] == [iso(123), iso(168)]
    assert "pending_alert" not in trip and "version" not in trip


def test_unknown_trip_and_path(app):
    assert app.request("GET", "/trips/" + "0" * 16)[0] == 404
    assert app.request("GET", "/nope")[0] == 404
    assert app.request("DELETE", "/trips")[0] == 404


@pytest.mark.parametrize("path,kind", [
    ("/", "text/html"), ("/app.js", "text/javascript"), ("/vendor/archivo.woff2", "font/woff2"),
])
def test_frontend_files_are_served_compressed(app, path, kind):
    r = api.route("GET", path, {}, app.store, app.provider, T0)
    name = path.lstrip("/") or "index.html"
    assert r["headers"]["content-type"].startswith(kind)
    assert gzip.decompress(base64.b64decode(r["body"])) == (FRONTEND / name).read_bytes()


def test_every_response_fits_the_function_url_limit(app):
    for name in api._frontend():
        assert len(api.route("GET", f"/{name}", {}, app.store, app.provider, T0)["body"]) < 5_000_000


@pytest.mark.parametrize("path", ["/../src/api.py", "/vendor/../../src/api.py", "//etc/passwd", "/vendor"])
def test_nothing_outside_the_frontend_is_served(app, path):
    assert app.request("GET", path)[0] == 404


def test_base64_body_is_accepted(app):
    raw = base64.b64encode(json.dumps(payload()).encode()).decode()
    r = api.route("POST", "/trips", {"body": raw, "isBase64Encoded": True}, app.store, app.provider, T0)
    assert r["statusCode"] == 201


LEG1, LEG2 = payload()["leg1"], payload()["leg2"]


@pytest.mark.parametrize("over,expected", [
    ({"leg1": None}, "leg1 is required"),
    ({"leg1": {**LEG1, "train": "see https://evil.example"}}, "leg1.train"),
    ({"leg1": {**LEG1, "arrival": "2026-12-20T10:00"}}, "UTC offset"),
    ({"leg1": {**LEG1, "arrival": iso(-300)}}, "leg1.arrival must be after"),
    ({"leg2": {**LEG2, "departure": iso(50)}}, "must be after leg1.arrival"),
    ({"leg2": {**LEG2, "departure": iso(9000), "arrival": iso(9100)}}, "within the next 3 days"),
    ({"scenario": "nope"}, "scenario"),
    ({"scenario": ["x"]}, "scenario"),
    ({"transfer_mode": ["x"]}, "transfer_mode"),
    ({"speed": 0}, "speed"),
    ({"speed": True}, "speed"),
])
def test_bad_input_is_rejected_with_a_useful_message(app, over, expected):
    with pytest.raises(api.ValidationError) as err:
        app.request("POST", "/trips", payload(**over))
    assert expected in str(err.value)


def test_a_connection_that_already_left_is_rejected(app):
    with pytest.raises(api.ValidationError, match="already passed"):
        app.request("POST", "/trips", payload(), now=T0 + 90 * 60)


@pytest.mark.parametrize("raw", ["", "{", "[]", "[" * 9000])
def test_malformed_json_is_a_400_not_a_500(app, raw):
    with pytest.raises(api.ValidationError):
        api.route("POST", "/trips", {"body": raw}, app.store, app.provider, T0)


# -------------------------------------------------- scenarios, end to end


def states(app, trip_id):
    seen = []
    for point in app.store.get(trip_id)["history"]:
        if not seen or seen[-1] != point["state"]:
            seen.append(point["state"])
    return seen


@pytest.mark.parametrize("scenario,expected_states,expected_alerts", [
    ("fog_buildup", ["SAFE", "AT_RISK", "MISSED"], ["AT RISK", "likely MISSED"]),
    ("patchy_updates", ["SAFE", "AT_RISK", "MISSED"], ["AT RISK", "likely MISSED"]),
    ("sudden_recovery", ["SAFE", "AT_RISK", "SAFE"], ["AT RISK", "back on track"]),
    ("wobble", ["SAFE", "AT_RISK"], ["AT RISK"]),
    ("last_train", ["SAFE", "AT_RISK", "MISSED"], ["AT RISK", "likely MISSED"]),
    ("no_data", ["AT_RISK"], ["AT RISK"]),
    ("clear", ["SAFE"], []),
])
@pytest.mark.parametrize("offset", range(0, 10, 3))
def test_scenario_at_speed_10(app, scenario, expected_states, expected_alerts, offset):
    """One check per real minute, whatever its phase relative to trip creation."""
    trip_id = app.create(scenario=scenario, speed=10)
    for i in range(0, 15):
        app.tick(i * 60 + offset * 6 + 1)
    assert states(app, trip_id) == expected_states
    assert app.kinds() == expected_alerts
    assert app.store.get(trip_id)["active"] is False


def test_alert_lists_alternatives_or_says_there_are_none(app):
    app.create()
    app.run_minutes(range(1, 40))
    assert "Simulated service A" in app.sent[-1][1]
    app.sent.clear()
    app.create(scenario="last_train")
    app.run_minutes(range(1, 40))
    assert "No later service found" in app.sent[-1][1]


def test_sns_subjects_are_valid(app):
    app.create(transfer_station="कानपुर")
    app.run_minutes(range(1, 40))
    assert app.sent
    for subject, _ in app.sent:
        assert subject.isascii() and len(subject) < 100 and "\n" not in subject


# ------------------------------------------------- overlap and failure


def test_overlapping_runs_alert_once(app):
    """Both runs read the trip before either writes; only one may publish."""
    app.create()
    now = T0 + 20 * 60
    snapshot_a, snapshot_b = next(app.store.active()), next(app.store.active())
    args = (app.store, app.provider, app.publish, now)
    assert checker.check_trip(snapshot_a, *args) == "alerted"
    assert checker.check_trip(snapshot_b, *args) == "lost_race"
    assert len(app.sent) == 1


def test_run_starting_mid_publish_does_not_alert_again(app):
    app.create()
    nested = []

    def slow_publish(subject, body):
        nested.append(app.tick(20 * 60 + 5))
        return app.publish(subject, body)

    app.tick(20 * 60, publish=slow_publish)
    assert nested == [{"in_flight": 1}]
    assert len(app.sent) == 1


def test_failed_publish_is_retried_and_sent_once(app):
    trip_id = app.create()

    def broken(subject, body):
        raise RuntimeError("SNS unavailable")

    assert app.tick(20 * 60, publish=broken) == {"error": 1}
    assert app.store.get(trip_id)["alerts_sent"] == 0
    assert app.tick(21 * 60) == {"alerted": 1}
    assert app.tick(22 * 60) == {"checked": 1}
    assert app.kinds() == ["AT RISK"]


def test_alert_that_fails_on_the_final_check_is_still_retried(app):
    trip_id = app.create()

    def broken(subject, body):
        raise RuntimeError("SNS unavailable")

    app.tick(130 * 60, publish=broken)  # past the point where the trip closes
    app.tick(131 * 60)
    assert app.kinds() == ["likely MISSED"]
    app.tick(132 * 60)
    assert app.store.get(trip_id)["active"] is False and len(app.sent) == 1


def test_provider_failure_keeps_last_delay_and_goes_stale(app):
    trip_id = app.create()
    app.tick(8 * 60)

    class Down:
        def get_update(self, *a):
            raise TimeoutError

        next_services = get_update

    checker.run(app.store, Down(), app.publish, T0 + 30 * 60)
    trip = app.store.get(trip_id)
    assert trip["data_status"] == "STALE" and trip["last_delay"] == 2
    assert trip["state"] == "AT_RISK" and len(trip["alternatives"]) == 2


def test_one_broken_trip_does_not_block_the_rest(app):
    bad, good = app.create(), app.create()
    app.store._table.update_item(Key={"trip_id": bad}, UpdateExpression="REMOVE leg1")
    assert app.tick(20 * 60) == {"error": 1, "alerted": 1}
    assert app.store.get(good)["state"] == "AT_RISK"


def test_update_never_recreates_a_trip_ttl_deleted(app):
    trip_id = app.create()
    app.store._table.delete_item(Key={"trip_id": trip_id})
    assert app.store.update(trip_id, 1, {"state": "SAFE"}) is False
    assert app.store.get(trip_id) is None
