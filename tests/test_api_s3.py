"""Run the full API test suite again with the S3 storage fallback."""
import importlib
import os
import sys
from pathlib import Path

import boto3
import pytest
from moto import mock_aws

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_api  # noqa: E402


@pytest.fixture
def app(monkeypatch):
    with mock_aws():
        boto3.client("s3", region_name="ap-south-1").create_bucket(
            Bucket="santa-test", CreateBucketConfiguration={"LocationConstraint": "ap-south-1"})
        monkeypatch.setenv("STORAGE", "s3")
        monkeypatch.setenv("BUCKET", "santa-test")
        import app as app_module
        importlib.reload(app_module)
        yield app_module
        monkeypatch.setenv("STORAGE", "dynamodb")


test_home_page_served = test_api.test_home_page_served
test_full_flow = test_api.test_full_flow
test_bad_credentials = test_api.test_bad_credentials
test_remove_member = test_api.test_remove_member
test_draw_needs_three = test_api.test_draw_needs_three
test_gift_ideas = test_api.test_gift_ideas
