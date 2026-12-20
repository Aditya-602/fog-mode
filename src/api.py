"""HTTP API behind a Lambda Function URL. It also serves the single-page frontend.

    GET  /            the frontend (and its .js, .css and font files)
    GET  /options     stations and scenarios for the form
    POST /trips       create a trip; returns its first assessment
    GET  /trips/{id}  latest assessment, as stored by the checker

CORS headers come from the Function URL configuration, not from this code.
"""

from __future__ import annotations

import base64
import gzip
import json
import os
import re
import time
from functools import lru_cache
from pathlib import Path

from log import log
from providers import SCENARIOS, get_provider
from stations import STATIONS
from store import TripStore
from trips import ValidationError, evaluate, parse_trip, public_view

MAX_BODY = 10_000
_TRIP_PATH = re.compile(r"/trips/([0-9a-f]{16})")
_deps = None


def handler(event, context):
    global _deps
    if _deps is None:
        _deps = (TripStore(os.environ["TABLE_NAME"]),
                 get_provider(os.environ.get("TRAIN_PROVIDER", "simulated")))
    method = event["requestContext"]["http"]["method"]
    path = event["rawPath"].rstrip("/") or "/"
    try:
        response = route(method, path, event, *_deps, now=int(time.time()))
    except ValidationError as err:
        response = _json(400, {"errors": err.errors})
    except Exception:
        log("request_failed", level="ERROR", method=method, path=path)
        response = _json(500, {"errors": ["internal error"]})
    log("request", method=method, path=path, status=response["statusCode"])
    return response


def route(method: str, path: str, event: dict, store, provider, now: int) -> dict:
    if method == "GET" and (name := path.lstrip("/") or "index.html") in (files := _frontend()):
        return _file(files[name])
    if (method, path) == ("GET", "/options"):
        return _json(200, {
            "stations": {code: name for code, (name, _) in STATIONS.items()},
            "scenarios": {key: sc.description for key, sc in SCENARIOS.items()},
        })
    if (method, path) == ("POST", "/trips"):
        trip = parse_trip(_body(event), now)
        changes, _ = evaluate(trip, provider, now)
        trip.update(changes)
        store.create(trip)
        log("trip_created", trip_id=trip["trip_id"], scenario=trip["scenario"], state=trip["state"])
        return _json(201, public_view(trip))
    match = _TRIP_PATH.fullmatch(path)
    if method == "GET" and match:
        trip = store.get(match.group(1))
        return _json(200, public_view(trip)) if trip else _json(404, {"errors": ["trip not found"]})
    return _json(404, {"errors": ["not found"]})


def _body(event: dict):
    raw = event.get("body") or ""
    try:
        if event.get("isBase64Encoded"):
            raw = base64.b64decode(raw).decode()
        if len(raw) > MAX_BODY:
            raise ValidationError(["body is too large"])
        return json.loads(raw)
    except (ValueError, RecursionError):
        raise ValidationError(["body must be valid JSON"]) from None


def _json(status: int, payload: dict) -> dict:
    return {
        "statusCode": status,
        "headers": {"content-type": "application/json", "cache-control": "no-store"},
        "body": json.dumps(payload, ensure_ascii=False),
    }


_TYPES = {
    ".html": "text/html; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".js": "text/javascript; charset=utf-8",
    ".woff2": "font/woff2",
}


@lru_cache
def _frontend() -> dict[str, Path]:
    """Every file we are willing to serve, by URL path. Requests are looked up
    here and never joined to a path, so they can't reach anything else."""
    # In Lambda the frontend/ folder is mounted at /opt as a layer.
    root = Path(os.environ.get("FRONTEND_DIR", "/opt"))
    return {p.relative_to(root).as_posix(): p for p in root.rglob("*") if p.suffix in _TYPES}


@lru_cache
def _encoded(path: Path, modified: int) -> str:
    # Function URLs don't compress, and every browser accepts gzip.
    return base64.b64encode(gzip.compress(path.read_bytes(), 6, mtime=0)).decode()


def _file(path: Path) -> dict:
    vendored = "vendor" in path.parts  # file names there carry a version
    return {
        "statusCode": 200,
        "headers": {
            "content-type": _TYPES[path.suffix],
            "content-encoding": "gzip",
            "cache-control": "public, max-age=604800" if vendored else "no-cache",
        },
        "body": _encoded(path, path.stat().st_mtime_ns),
        "isBase64Encoded": True,
    }
