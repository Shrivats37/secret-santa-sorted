"""End-to-end API tests against a mocked DynamoDB (moto)."""

import importlib
import json
import os
import sys
from pathlib import Path
from unittest import mock

import boto3
import pytest
from moto import mock_aws

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

os.environ.update({
    "AWS_DEFAULT_REGION": "ap-south-1",
    "AWS_ACCESS_KEY_ID": "test",
    "AWS_SECRET_ACCESS_KEY": "test",
    "TABLE_NAME": "SantaTest",
    "GIFT_IDEAS_MODEL_ID": "test-model",
})


@pytest.fixture
def app():
    with mock_aws():
        boto3.client("dynamodb").create_table(
            TableName="SantaTest",
            BillingMode="PAY_PER_REQUEST",
            AttributeDefinitions=[
                {"AttributeName": "pk", "AttributeType": "S"},
                {"AttributeName": "sk", "AttributeType": "S"},
            ],
            KeySchema=[
                {"AttributeName": "pk", "KeyType": "HASH"},
                {"AttributeName": "sk", "KeyType": "RANGE"},
            ],
        )
        import app as app_module
        importlib.reload(app_module)
        yield app_module


def call(app, method, path, body=None, cred=None, query=None):
    event = {
        "requestContext": {"http": {"method": method}},
        "rawPath": path,
        "headers": {"authorization": f"Bearer {cred}"} if cred else {},
        "queryStringParameters": query,
        "body": json.dumps(body) if body is not None else None,
    }
    resp = app.handler(event, None)
    data = json.loads(resp["body"]) if resp["headers"]["content-type"] == "application/json" else resp["body"]
    return resp["statusCode"], data


def make_group(app, n=4):
    status, g = call(app, "POST", "/api/groups", {
        "name": "Hostel C Wing", "organizerName": "Pihu", "budget": 500, "exchangeDate": "2026-12-25",
    })
    assert status == 201
    creds = {"Pihu": g["credential"]}
    for name in ["Aman", "Riya", "Kabir", "Zoya", "Dev"][: n - 1]:
        status, j = call(app, "POST", f"/api/groups/{g['groupId']}/join", {"invite": g["invite"], "name": name})
        assert status == 201, j
        creds[name] = j["credential"]
    return g, creds


def test_home_page_served(app):
    status, html = call(app, "GET", "/")
    assert status == 200 and "Secret Santa" in html


def test_full_flow(app):
    g, creds = make_group(app, 5)

    # public join page info
    status, info = call(app, "GET", f"/api/groups/{g['groupId']}", query={"invite": g["invite"]})
    assert status == 200 and info["group"]["memberCount"] == 5
    status, _ = call(app, "GET", f"/api/groups/{g['groupId']}", query={"invite": "wrong"})
    assert status == 403

    # duplicate name
    status, err = call(app, "POST", f"/api/groups/{g['groupId']}/join", {"invite": g["invite"], "name": "aman"})
    assert status == 409

    # wishlists
    status, _ = call(app, "PUT", "/api/me/wishlist", {"wishlist": ["Woollen socks", "  ", "Gajak"], "note": "Size M"}, creds["Riya"])
    assert status == 200
    status, me = call(app, "GET", "/api/me", cred=creds["Riya"])
    assert me["me"]["wishlist"] == ["Woollen socks", "Gajak"]
    assert me["giftee"] is None
    assert "exclusions" not in me  # only organizer sees rules

    # only organizer can draw
    status, _ = call(app, "POST", "/api/admin/draw", cred=creds["Aman"])
    assert status == 403

    # exclusion rule: Aman and Riya can't draw each other
    status, me_admin = call(app, "GET", "/api/me", cred=creds["Pihu"])
    ids = {m["name"]: m["id"] for m in me_admin["members"]}
    status, ex = call(app, "PUT", "/api/admin/exclusions", {"exclusions": [[ids["Aman"], ids["Riya"]]]}, creds["Pihu"])
    assert status == 200 and len(ex["exclusions"]) == 1

    # messages blocked before draw
    status, _ = call(app, "GET", "/api/messages", cred=creds["Aman"], query={"thread": "giftee"})
    assert status == 409

    status, d = call(app, "POST", "/api/admin/draw", cred=creds["Pihu"])
    assert status == 200 and d["count"] == 5
    status, _ = call(app, "POST", "/api/admin/draw", cred=creds["Pihu"])
    assert status == 409

    # everyone has a giftee, no self, a full permutation, rule respected
    giftees = {}
    for name, cred in creds.items():
        _, view = call(app, "GET", "/api/me", cred=cred)
        assert view["giftee"] is not None
        giftees[name] = view["giftee"]["name"]
        # nobody learns who their Santa is from the API
        assert "santaId" not in json.dumps(view)
    assert all(k != v for k, v in giftees.items())
    assert sorted(giftees.values()) == sorted(creds)
    assert giftees["Aman"] != "Riya" and giftees["Riya"] != "Aman"

    # Riya's santa sees Riya's wishlist
    santa = next(n for n, gname in giftees.items() if gname == "Riya")
    _, sv = call(app, "GET", "/api/me", cred=creds[santa])
    assert sv["giftee"]["wishlist"] == ["Woollen socks", "Gajak"]

    # anonymous chat: santa -> Riya, Riya replies
    status, _ = call(app, "POST", "/api/messages", {"thread": "giftee", "text": "Do you like dark chocolate?"}, creds[santa])
    assert status == 201
    _, inbox = call(app, "GET", "/api/messages", cred=creds["Riya"], query={"thread": "santa"})
    assert [m["text"] for m in inbox["messages"]] == ["Do you like dark chocolate?"]
    assert inbox["messages"][0]["mine"] is False
    call(app, "POST", "/api/messages", {"thread": "santa", "text": "Yes please!"}, creds["Riya"])
    _, outbox = call(app, "GET", "/api/messages", cred=creds[santa], query={"thread": "giftee"})
    assert [(m["mine"], m["text"]) for m in outbox["messages"]] == [(True, "Do you like dark chocolate?"), (False, "Yes please!")]

    # gift ready status visible to organizer
    call(app, "POST", "/api/me/status", {"giftReady": True}, creds["Kabir"])
    _, adm = call(app, "GET", "/api/me", cred=creds["Pihu"])
    assert next(m for m in adm["members"] if m["name"] == "Kabir")["giftReady"] is True

    # joining after draw is closed
    status, _ = call(app, "POST", f"/api/groups/{g['groupId']}/join", {"invite": g["invite"], "name": "Late"})
    assert status == 409


def test_bad_credentials(app):
    g, creds = make_group(app, 3)
    gid, mid, _ = creds["Aman"].split(".")
    status, _ = call(app, "GET", "/api/me", cred=f"{gid}.{mid}.notthetoken")
    assert status == 401
    status, _ = call(app, "GET", "/api/me")
    assert status == 401


def test_remove_member(app):
    g, creds = make_group(app, 4)
    _, adm = call(app, "GET", "/api/me", cred=creds["Pihu"])
    ids = {m["name"]: m["id"] for m in adm["members"]}
    call(app, "PUT", "/api/admin/exclusions", {"exclusions": [[ids["Aman"], ids["Riya"]]]}, creds["Pihu"])
    status, _ = call(app, "POST", "/api/admin/remove", {"memberId": ids["Aman"]}, creds["Pihu"])
    assert status == 200
    _, adm = call(app, "GET", "/api/me", cred=creds["Pihu"])
    assert len(adm["members"]) == 3 and adm["exclusions"] == []
    status, _ = call(app, "GET", "/api/me", cred=creds["Aman"])
    assert status == 401


def test_draw_needs_three(app):
    g, creds = make_group(app, 2)
    status, err = call(app, "POST", "/api/admin/draw", cred=creds["Pihu"])
    assert status == 400 and "at least 3" in err["error"]


def test_gift_ideas(app):
    g, creds = make_group(app, 3)
    call(app, "POST", "/api/admin/draw", cred=creds["Pihu"])
    fake = mock.Mock()
    fake.converse.return_value = {"output": {"message": {"content": [{"text":
        'Here you go: [{"idea": "Hand-knit muffler", "why": "Warm for Varanasi mornings", "price": 450}]'}]}}}
    app._bedrock = fake
    status, out = call(app, "POST", "/api/ideas", {"hint": "loves tea"}, creds["Aman"])
    assert status == 200
    assert out["ideas"][0]["idea"] == "Hand-knit muffler"
    assert out["ideasLeft"] == 4
    prompt = fake.converse.call_args.kwargs["messages"][0]["content"][0]["text"]
    assert "Rs 500" in prompt and "loves tea" in prompt
