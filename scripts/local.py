#!/usr/bin/env python3
"""Run the real Lambda handlers locally. No AWS account or Docker needed.

    .venv/bin/python scripts/local.py check              # walk through scenarios and print them
    .venv/bin/python scripts/local.py serve [tick_secs]  # app on http://localhost:8000

DynamoDB, SNS and SQS are in-memory (moto). An SQS queue subscribed to the
topic stands in for the email inbox, so what it receives is what SNS delivered.
"""
import base64
import json
import os
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "src"), str(ROOT / "scripts")]
os.environ.update(AWS_ACCESS_KEY_ID="local", AWS_SECRET_ACCESS_KEY="local", AWS_SESSION_TOKEN="local",
                  AWS_DEFAULT_REGION="us-east-1", TABLE_NAME="trips", FRONTEND_DIR=str(ROOT / "frontend"))
os.environ.pop("AWS_PROFILE", None)

import boto3  # noqa: E402
from moto import mock_aws  # noqa: E402

mock_aws().start()
boto3.client("dynamodb").create_table(
    TableName="trips", BillingMode="PAY_PER_REQUEST",
    KeySchema=[{"AttributeName": "trip_id", "KeyType": "HASH"}],
    AttributeDefinitions=[{"AttributeName": "trip_id", "AttributeType": "S"}])
TOPIC = os.environ["TOPIC_ARN"] = boto3.client("sns").create_topic(Name="alerts")["TopicArn"]
SQS = boto3.client("sqs")
INBOX = SQS.create_queue(QueueName="inbox")["QueueUrl"]
boto3.client("sns").subscribe(TopicArn=TOPIC, Protocol="sqs", Endpoint=SQS.get_queue_attributes(
    QueueUrl=INBOX, AttributeNames=["QueueArn"])["Attributes"]["QueueArn"])

import api  # noqa: E402
import checker  # noqa: E402

LOCK = threading.Lock()


def call_api(method, path, body=None):
    event = {"rawPath": path, "requestContext": {"http": {"method": method}}, "body": body}
    with LOCK:
        return api.handler(event, None)


def run_checker():
    with LOCK:
        return checker.handler({"source": "aws.events"}, None)


def inbox():
    messages = []
    while batch := SQS.receive_message(QueueUrl=INBOX, MaxNumberOfMessages=10).get("Messages"):
        for m in batch:
            messages.append(json.loads(m["Body"]))
            SQS.delete_message(QueueUrl=INBOX, ReceiptHandle=m["ReceiptHandle"])
    return messages


def check():
    """One simulated EventBridge tick per minute at speed 10, with the clock patched forward."""
    import subprocess
    real = time.time()
    for scenario in ("fog_buildup", "patchy_updates", "sudden_recovery", "wobble"):
        print(f"\n=== {scenario} ===", flush=True)
        payload = subprocess.check_output([sys.executable, str(ROOT / "scripts/demo_trip.py"), scenario, "10"], text=True)
        with patch("time.time", lambda: real):
            created = json.loads(call_api("POST", "/trips", payload)["body"])
        for minute in range(1, 14):
            with patch("time.time", lambda: real + minute * 60 + 1):
                run_checker()
            for mail in inbox():
                print(f"\n--- inbox: {mail['Subject']}\n{mail['Message']}\n---", flush=True)
        final = json.loads(call_api("GET", f"/trips/{created['trip_id']}")["body"])
        print("states:", [p["state"] for p in final["history"]], "alerts_sent:", final["alerts_sent"], flush=True)


class Handler(BaseHTTPRequestHandler):
    def _serve(self):
        body = self.rfile.read(int(self.headers.get("content-length") or 0)).decode()
        r = call_api(self.command, self.path.split("?")[0], body)
        data = base64.b64decode(r["body"]) if r.get("isBase64Encoded") else r["body"].encode()
        self.send_response(r["statusCode"])
        for k, v in r["headers"].items():
            self.send_header(k, v)
        self.send_header("content-length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    do_GET = do_POST = _serve

    def log_message(self, *args):
        pass


def serve(tick):
    def loop():
        while True:
            time.sleep(tick)
            run_checker()
    threading.Thread(target=loop, daemon=True).start()
    print(f"http://localhost:8000 (checker every {tick}s)", flush=True)
    ThreadingHTTPServer(("127.0.0.1", 8000), Handler).serve_forever()


if __name__ == "__main__":
    if sys.argv[1:2] == ["serve"]:
        serve(int(sys.argv[2]) if len(sys.argv) > 2 else 60)
    else:
        check()
