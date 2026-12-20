"""One JSON object per line, so CloudWatch Logs Insights can query every field."""

import json
import sys
import traceback


def log(event: str, level: str = "INFO", **fields) -> None:
    if sys.exc_info()[0] is not None:
        fields["error"] = traceback.format_exc(limit=8)
    print(json.dumps({"level": level, "event": event, **fields}, default=str), flush=True)
