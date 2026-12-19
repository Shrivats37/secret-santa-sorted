"""Run the whole app on your laptop, no AWS account needed.

    pip install boto3 "moto[dynamodb]"
    python dev_server.py            # open http://localhost:8000

DynamoDB is faked in memory with moto (data is lost when you stop it),
and AI gift ideas return sample answers instead of calling Bedrock.
"""

import json
import os
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest import mock
from urllib.parse import parse_qsl, urlsplit

os.environ.setdefault("AWS_DEFAULT_REGION", "ap-south-1")
os.environ.setdefault("AWS_ACCESS_KEY_ID", "local")
os.environ.setdefault("AWS_SECRET_ACCESS_KEY", "local")
os.environ.setdefault("TABLE_NAME", "SantaLocal")
os.environ.setdefault("GIFT_IDEAS_MODEL_ID", "local-fake")

from moto import mock_aws  # noqa: E402

mock_aws().start()
import boto3  # noqa: E402

boto3.client("dynamodb").create_table(
    TableName=os.environ["TABLE_NAME"],
    BillingMode="PAY_PER_REQUEST",
    AttributeDefinitions=[{"AttributeName": "pk", "AttributeType": "S"}, {"AttributeName": "sk", "AttributeType": "S"}],
    KeySchema=[{"AttributeName": "pk", "KeyType": "HASH"}, {"AttributeName": "sk", "KeyType": "RANGE"}],
)

sys.path.insert(0, str(Path(__file__).parent / "src"))
import app  # noqa: E402

SAMPLE = [
    {"idea": "Hand-knit woollen muffler", "why": "Soft, warm and perfect for foggy winter mornings.", "price": 450},
    {"idea": "Gajak and chikki gift box", "why": "A classic winter treat that everyone in the hostel will want a bite of.", "price": 300},
    {"idea": "Insulated steel tea flask", "why": "Keeps chai hot through late-night study sessions.", "price": 499},
    {"idea": "Fleece-lined hand warmer gloves", "why": "Touchscreen tips so they can still use their phone.", "price": 350},
    {"idea": "Pocket diary for 2027", "why": "A fresh start for the new year, with room for doodles.", "price": 199},
]
fake = mock.Mock()
fake.converse.return_value = {"output": {"message": {"content": [{"text": json.dumps(SAMPLE)}]}}}
app._bedrock = fake


class Handler(BaseHTTPRequestHandler):
    def _go(self):
        url = urlsplit(self.path)
        length = int(self.headers.get("content-length") or 0)
        body = self.rfile.read(length).decode() if length else None
        event = {
            "requestContext": {"http": {"method": self.command}},
            "rawPath": url.path,
            "queryStringParameters": dict(parse_qsl(url.query)) or None,
            "headers": {k.lower(): v for k, v in self.headers.items()},
            "body": body,
        }
        resp = app.handler(event, None)
        payload = resp["body"].encode()
        self.send_response(resp["statusCode"])
        for k, v in resp["headers"].items():
            self.send_header(k, v)
        self.send_header("content-length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)

    do_GET = do_POST = do_PUT = do_DELETE = _go

    def log_message(self, fmt, *args):
        sys.stderr.write("  %s %s\n" % (self.command, self.path))


if __name__ == "__main__":
    port = int(os.environ.get("PORT", 8000))
    print(f"Secret Santa, Sorted running at http://localhost:{port}")
    ThreadingHTTPServer(("127.0.0.1", port), Handler).serve_forever()
