"""Tiny S3-backed stand-in for the DynamoDB table.

Used only where DynamoDB isn't available (for example a locked-down AWS
workshop sandbox). It supports exactly the calls app.py makes: items are
stored as JSON objects at  <prefix><pk>/<sk>  and a "query" is an S3 prefix
listing, which comes back in the same sorted order DynamoDB would use.
Set STORAGE=s3 and BUCKET=<bucket name> to turn it on.
"""

import json
import re

import boto3


def _flatten(cond):
    """Turn a boto3 Key condition into a list of (operator, name, value)."""
    expr = cond.get_expression()
    op = expr["operator"]
    if op == "AND":
        out = []
        for part in expr["values"]:
            out.extend(_flatten(part))
        return out
    key, value = expr["values"]
    return [(op, key.name, value)]


class S3Table:
    def __init__(self, bucket, prefix="secret-santa/"):
        self.s3 = boto3.client("s3")
        self.bucket = bucket
        self.prefix = prefix

    def _key(self, pk, sk):
        return f"{self.prefix}{pk}/{sk}"

    def _load(self, key):
        try:
            body = self.s3.get_object(Bucket=self.bucket, Key=key)["Body"].read()
        except self.s3.exceptions.NoSuchKey:
            return None
        return json.loads(body)

    def _save(self, item):
        self.s3.put_object(
            Bucket=self.bucket,
            Key=self._key(item["pk"], item["sk"]),
            Body=json.dumps(item).encode(),
            ContentType="application/json",
        )

    # --- the DynamoDB Table methods app.py uses ---------------------------

    def get_item(self, Key):
        item = self._load(self._key(Key["pk"], Key["sk"]))
        return {"Item": item} if item else {}

    def put_item(self, Item, **_ignored):
        self._save(Item)
        return {}

    def delete_item(self, Key):
        self.s3.delete_object(Bucket=self.bucket, Key=self._key(Key["pk"], Key["sk"]))
        return {}

    def query(self, KeyConditionExpression, ScanIndexForward=True, Limit=None, **_ignored):
        pk, sk_prefix = None, ""
        for op, name, value in _flatten(KeyConditionExpression):
            if name == "pk":
                pk = value
            elif name == "sk" and op == "begins_with":
                sk_prefix = value
        prefix = self._key(pk, sk_prefix)
        keys = []
        for page in self.s3.get_paginator("list_objects_v2").paginate(Bucket=self.bucket, Prefix=prefix):
            keys.extend(o["Key"] for o in page.get("Contents", []))
        keys.sort()
        if not ScanIndexForward:
            keys.reverse()
        if Limit:
            keys = keys[:Limit]
        items = [i for i in (self._load(k) for k in keys) if i]
        return {"Items": items}

    def update_item(self, Key, UpdateExpression, ExpressionAttributeValues, **_ignored):
        item = self._load(self._key(Key["pk"], Key["sk"]))
        if item is None:
            raise KeyError("item not found")
        _apply(item, UpdateExpression, ExpressionAttributeValues)
        self._save(item)
        return {}

    def transact_updates(self, actions):
        """All-or-nothing-ish: check every condition first, then write."""
        loaded = []
        for action in actions:
            u = action["Update"]
            item = self._load(self._key(u["Key"]["pk"], u["Key"]["sk"]))
            cond = u.get("ConditionExpression", "")
            vals = u["ExpressionAttributeValues"]
            if item is None:
                raise RuntimeError("TransactionCanceled: missing item")
            if cond == "drawn = :f" and bool(item.get("drawn")) != bool(vals[":f"]):
                raise RuntimeError("TransactionCanceled: already drawn")
            loaded.append((item, u))
        for item, u in loaded:
            _apply(item, u["UpdateExpression"], u["ExpressionAttributeValues"])
            self._save(item)


def _apply(item, expression, values):
    expression = expression.strip()
    if expression.startswith("SET "):
        for part in expression[4:].split(","):
            name, ref = [x.strip() for x in part.split("=")]
            item[name] = values[ref]
    elif expression.startswith("ADD "):
        m = re.fullmatch(r"ADD (\w+) (:\w+)", expression)
        name, ref = m.group(1), m.group(2)
        item[name] = int(item.get(name, 0)) + int(values[ref])
    else:
        raise ValueError(f"Unsupported update: {expression}")
