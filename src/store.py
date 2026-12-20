"""DynamoDB access. Every checker write is conditional on the version it read."""

from __future__ import annotations

from decimal import Decimal
from typing import Iterator, Optional

import boto3
from boto3.dynamodb.conditions import Attr
from botocore.exceptions import ClientError


class TripStore:
    def __init__(self, table_name: str, resource=None):
        self._table = (resource or boto3.resource("dynamodb")).Table(table_name)

    def create(self, trip: dict) -> None:
        self._table.put_item(Item=trip, ConditionExpression=Attr("trip_id").not_exists())

    def get(self, trip_id: str) -> Optional[dict]:
        item = self._table.get_item(Key={"trip_id": trip_id}, ConsistentRead=True).get("Item")
        return _plain(item) if item else None

    def active(self) -> Iterator[dict]:
        kwargs = {"FilterExpression": Attr("active").eq(True), "ConsistentRead": True}
        while True:
            page = self._table.scan(**kwargs)
            yield from (_plain(i) for i in page["Items"])
            if "LastEvaluatedKey" not in page:
                return
            kwargs["ExclusiveStartKey"] = page["LastEvaluatedKey"]

    def update(self, trip_id: str, version: int, changes: dict) -> bool:
        """Apply `changes` only if nobody has written since `version` was read.

        False means another run got there first, or TTL deleted the trip. The
        caller must then do nothing, which is what prevents double alerts.
        """
        changes = {**changes, "version": version + 1}
        names = {f"#{i}": key for i, key in enumerate(changes)}
        values = {f":{i}": value for i, value in enumerate(changes.values())}
        try:
            self._table.update_item(
                Key={"trip_id": trip_id},
                UpdateExpression="SET " + ", ".join(f"#{i} = :{i}" for i in range(len(changes))),
                ConditionExpression="#v = :expected",
                ExpressionAttributeNames={**names, "#v": "version"},
                ExpressionAttributeValues={**values, ":expected": version},
            )
            return True
        except ClientError as err:
            if err.response["Error"]["Code"] == "ConditionalCheckFailedException":
                return False
            raise


def _plain(value):
    """boto3 returns every number as Decimal. All of ours are whole."""
    if isinstance(value, Decimal):
        return int(value)
    if isinstance(value, dict):
        return {k: _plain(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_plain(v) for v in value]
    return value
