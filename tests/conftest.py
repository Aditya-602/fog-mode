import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

# Tests must never reach a real AWS account, whatever the developer has configured.
os.environ.update(
    AWS_ACCESS_KEY_ID="testing",
    AWS_SECRET_ACCESS_KEY="testing",
    AWS_SESSION_TOKEN="testing",
    AWS_DEFAULT_REGION="us-east-1",
    TABLE_NAME="trips-test",
    FRONTEND_DIR=str(Path(__file__).resolve().parents[1] / "frontend"),
)
os.environ.pop("AWS_PROFILE", None)
