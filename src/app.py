"""Secret Santa, Sorted - one AWS Lambda function behind API Gateway (HTTP API).

It serves the web app at "/" and a small JSON API under "/api".
All data lives in a single DynamoDB table:

    pk = GROUP#<groupId>   sk = META                      group settings
    pk = GROUP#<groupId>   sk = MEMBER#<memberId>         one person + wishlist
    pk = GROUP#<groupId>   sk = MSG#<santa>><giftee>#...  anonymous messages

Every item gets a TTL, so DynamoDB deletes the group 90 days after creation.
Nobody has a password: each person gets a private key (a long random
token). We only store a SHA-256 hash of it, like a password hash.
"""

import base64
import hashlib
import hmac
import json
import os
import re
import secrets
import time
from datetime import datetime, timezone
from pathlib import Path

import boto3
from boto3.dynamodb.conditions import Attr, Key
from botocore.exceptions import ClientError

from draw import DrawError, make_draw

TABLE_NAME = os.environ.get("TABLE_NAME", "SecretSantaSorted")
GIFT_IDEAS_MODEL_ID = os.environ.get("GIFT_IDEAS_MODEL_ID", "")
KEEP_DAYS = 90
MAX_MEMBERS = 80
MAX_IDEAS_PER_PERSON = 5

STORAGE = os.environ.get("STORAGE", "dynamodb")
_dynamodb = boto3.resource("dynamodb")
if STORAGE == "s3":
    # Fallback for places without DynamoDB, e.g. a locked-down workshop sandbox.
    from store_s3 import S3Table
    _table = S3Table(os.environ["BUCKET"], os.environ.get("PREFIX", "secret-santa/"))
else:
    _table = _dynamodb.Table(TABLE_NAME)
_bedrock = None
_INDEX_HTML = None


# ---------------------------------------------------------------- helpers

class ApiError(Exception):
    def __init__(self, status, message):
        super().__init__(message)
        self.status = status
        self.message = message


def _now_iso():
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


def _ttl():
    return int(time.time()) + KEEP_DAYS * 24 * 3600


def _hash(token):
    return hashlib.sha256(token.encode()).hexdigest()


def _new_id():
    return secrets.token_hex(5)


def _clean(value, field, max_len, required=True):
    text = re.sub(r"\s+", " ", str(value or "")).strip()
    if required and not text:
        raise ApiError(400, f"Please fill in {field}.")
    if len(text) > max_len:
        raise ApiError(400, f"{field.capitalize()} is too long (max {max_len} characters).")
    return text


def _json(status, body):
    return {
        "statusCode": status,
        "headers": {
            "content-type": "application/json",
            "cache-control": "no-store",
        },
        "body": json.dumps(body, default=_decimal_default),
    }


def _decimal_default(value):
    try:
        return int(value) if value == int(value) else float(value)
    except Exception:
        return str(value)


def _body(event):
    raw = event.get("body") or ""
    if event.get("isBase64Encoded"):
        raw = base64.b64decode(raw).decode()
    if not raw:
        return {}
    try:
        data = json.loads(raw)
    except ValueError:
        raise ApiError(400, "Request body must be JSON.")
    if not isinstance(data, dict):
        raise ApiError(400, "Request body must be a JSON object.")
    return data


def _index_html():
    global _INDEX_HTML
    if _INDEX_HTML is None:
        _INDEX_HTML = (Path(__file__).parent / "static" / "index.html").read_text()
    return _INDEX_HTML


# ---------------------------------------------------------------- data access

def _get_meta(gid):
    item = _table.get_item(Key={"pk": f"GROUP#{gid}", "sk": "META"}).get("Item")
    if not item:
        raise ApiError(404, "This group doesn't exist (or it has expired).")
    return item


def _get_members(gid):
    items, kwargs = [], {
        "KeyConditionExpression": Key("pk").eq(f"GROUP#{gid}") & Key("sk").begins_with("MEMBER#")
    }
    while True:
        resp = _table.query(**kwargs)
        items.extend(resp.get("Items", []))
        if "LastEvaluatedKey" not in resp:
            break
        kwargs["ExclusiveStartKey"] = resp["LastEvaluatedKey"]
    items.sort(key=lambda m: m.get("joinedAt", ""))
    return items


def _get_member(gid, mid):
    return _table.get_item(Key={"pk": f"GROUP#{gid}", "sk": f"MEMBER#{mid}"}).get("Item")


def _put_member(gid, name, is_admin):
    mid = _new_id()
    token = secrets.token_urlsafe(24)
    _table.put_item(
        Item={
            "pk": f"GROUP#{gid}",
            "sk": f"MEMBER#{mid}",
            "memberId": mid,
            "name": name,
            "tokenHash": _hash(token),
            "isAdmin": is_admin,
            "wishlist": [],
            "note": "",
            "giftReady": False,
            "ideasUsed": 0,
            "joinedAt": _now_iso(),
            "ttl": _ttl(),
        },
        ConditionExpression=Attr("pk").not_exists(),
    )
    return mid, f"{gid}.{mid}.{token}"


def _auth(event):
    """Read 'Authorization: Bearer <groupId>.<memberId>.<token>'."""
    header = (event.get("headers") or {}).get("authorization", "")
    cred = header[7:] if header.lower().startswith("bearer ") else ""
    parts = cred.split(".")
    if len(parts) != 3 or not all(parts):
        raise ApiError(401, "Missing or broken private link. Open your private link again.")
    gid, mid, token = parts
    member = _get_member(gid, mid)
    if not member or not hmac.compare_digest(member["tokenHash"], _hash(token)):
        raise ApiError(401, "This private link isn't valid for this group.")
    return gid, member


def _require_admin(member):
    if not member.get("isAdmin"):
        raise ApiError(403, "Only the organizer can do this.")


def _public_member(m, viewer_is_admin):
    out = {
        "id": m["memberId"],
        "name": m["name"],
        "isAdmin": bool(m.get("isAdmin")),
        "hasWishlist": bool(m.get("wishlist") or m.get("note")),
    }
    if viewer_is_admin:
        out["giftReady"] = bool(m.get("giftReady"))
    return out


def _group_view(meta, member_count):
    return {
        "id": meta["groupId"],
        "name": meta["name"],
        "budget": meta.get("budget", 0),
        "exchangeDate": meta.get("exchangeDate", ""),
        "drawn": bool(meta.get("drawn")),
        "memberCount": member_count,
    }


# ---------------------------------------------------------------- routes

def create_group(event, _params):
    data = _body(event)
    name = _clean(data.get("name"), "the group name", 60)
    organizer = _clean(data.get("organizerName"), "your name", 40)
    exchange_date = _clean(data.get("exchangeDate"), "the exchange date", 10, required=False)
    if exchange_date and not re.fullmatch(r"\d{4}-\d{2}-\d{2}", exchange_date):
        raise ApiError(400, "Exchange date should look like 2026-12-25.")
    try:
        budget = int(data.get("budget") or 0)
    except (TypeError, ValueError):
        raise ApiError(400, "Budget should be a number.")
    if budget < 0 or budget > 100000:
        raise ApiError(400, "Budget should be between ₹0 and ₹1,00,000.")

    gid = _new_id()
    invite = secrets.token_urlsafe(9)
    _table.put_item(
        Item={
            "pk": f"GROUP#{gid}",
            "sk": "META",
            "groupId": gid,
            "name": name,
            "budget": budget,
            "exchangeDate": exchange_date,
            "invite": invite,
            "inviteHash": _hash(invite),
            "drawn": False,
            "exclusions": [],
            "createdAt": _now_iso(),
            "ttl": _ttl(),
        },
        ConditionExpression=Attr("pk").not_exists(),
    )
    mid, cred = _put_member(gid, organizer, True)
    return _json(201, {"groupId": gid, "invite": invite, "memberId": mid, "credential": cred})


def group_public(event, params):
    gid = params["gid"]
    invite = (event.get("queryStringParameters") or {}).get("invite", "")
    meta = _get_meta(gid)
    if not hmac.compare_digest(meta["inviteHash"], _hash(invite)):
        raise ApiError(403, "This invite link isn't right. Ask the organizer to share it again.")
    return _json(200, {"group": _group_view(meta, len(_get_members(gid)))})


def join_group(event, params):
    gid = params["gid"]
    data = _body(event)
    meta = _get_meta(gid)
    if not hmac.compare_digest(meta["inviteHash"], _hash(str(data.get("invite", "")))):
        raise ApiError(403, "This invite link isn't right. Ask the organizer to share it again.")
    if meta.get("drawn"):
        raise ApiError(409, "Names have already been drawn for this group, so it's closed to new people.")
    name = _clean(data.get("name"), "your name", 40)
    members = _get_members(gid)
    if len(members) >= MAX_MEMBERS:
        raise ApiError(409, f"This group is full ({MAX_MEMBERS} people).")
    if any(m["name"].lower() == name.lower() for m in members):
        raise ApiError(409, "Someone in this group already uses that name. Add an initial, like 'Aman K'.")
    mid, cred = _put_member(gid, name, False)
    return _json(201, {"groupId": gid, "memberId": mid, "credential": cred})


def me(event, _params):
    gid, member = _auth(event)
    meta = _get_meta(gid)
    members = _get_members(gid)
    is_admin = bool(member.get("isAdmin"))
    out = {
        "group": _group_view(meta, len(members)),
        "me": {
            "id": member["memberId"],
            "name": member["name"],
            "isAdmin": is_admin,
            "wishlist": member.get("wishlist", []),
            "note": member.get("note", ""),
            "giftReady": bool(member.get("giftReady")),
            "ideasLeft": MAX_IDEAS_PER_PERSON - int(member.get("ideasUsed", 0)),
        },
        "members": [_public_member(m, is_admin) for m in members],
        "giftee": None,
    }
    if is_admin:
        out["exclusions"] = meta.get("exclusions", [])
    if not meta.get("drawn"):
        out["invite"] = meta.get("invite", "")
    if meta.get("drawn") and member.get("gifteeId"):
        giftee = _get_member(gid, member["gifteeId"])
        if giftee:
            out["giftee"] = {
                "name": giftee["name"],
                "wishlist": giftee.get("wishlist", []),
                "note": giftee.get("note", ""),
            }
    return _json(200, out)


def save_wishlist(event, _params):
    gid, member = _auth(event)
    data = _body(event)
    items = data.get("wishlist") or []
    if not isinstance(items, list) or len(items) > 10:
        raise ApiError(400, "Keep your wishlist to 10 items or fewer.")
    clean_items = [_clean(i, "a wishlist item", 200) for i in items if str(i or "").strip()]
    note = _clean(data.get("note"), "your note", 400, required=False)
    _table.update_item(
        Key={"pk": f"GROUP#{gid}", "sk": f"MEMBER#{member['memberId']}"},
        UpdateExpression="SET wishlist = :w, note = :n",
        ExpressionAttributeValues={":w": clean_items, ":n": note},
    )
    return _json(200, {"wishlist": clean_items, "note": note})


def set_status(event, _params):
    gid, member = _auth(event)
    ready = bool(_body(event).get("giftReady"))
    _table.update_item(
        Key={"pk": f"GROUP#{gid}", "sk": f"MEMBER#{member['memberId']}"},
        UpdateExpression="SET giftReady = :r",
        ExpressionAttributeValues={":r": ready},
    )
    return _json(200, {"giftReady": ready})


def _thread(gid, member, which):
    meta = _get_meta(gid)
    if not meta.get("drawn"):
        raise ApiError(409, "Messages open after names are drawn.")
    if which == "giftee":
        other = member.get("gifteeId")
        return f"{member['memberId']}>{other}", "santa"
    if which == "santa":
        other = member.get("santaId")
        return f"{other}>{member['memberId']}", "giftee"
    raise ApiError(400, "thread must be 'giftee' or 'santa'.")


def list_messages(event, _params):
    gid, member = _auth(event)
    which = (event.get("queryStringParameters") or {}).get("thread", "")
    thread, my_role = _thread(gid, member, which)
    resp = _table.query(
        KeyConditionExpression=Key("pk").eq(f"GROUP#{gid}") & Key("sk").begins_with(f"MSG#{thread}#"),
        ScanIndexForward=True,
        Limit=200,
    )
    msgs = [
        {"mine": m["fromRole"] == my_role, "text": m["text"], "at": m["at"]}
        for m in resp.get("Items", [])
    ]
    return _json(200, {"messages": msgs})


def send_message(event, _params):
    gid, member = _auth(event)
    data = _body(event)
    thread, my_role = _thread(gid, member, data.get("thread", ""))
    text = _clean(data.get("text"), "a message", 500)
    at = _now_iso()
    _table.put_item(
        Item={
            "pk": f"GROUP#{gid}",
            "sk": f"MSG#{thread}#{at}#{secrets.token_hex(3)}",
            "fromRole": my_role,
            "text": text,
            "at": at,
            "ttl": _ttl(),
        }
    )
    return _json(201, {"message": {"mine": True, "text": text, "at": at}})


def gift_ideas(event, _params):
    gid, member = _auth(event)
    if not GIFT_IDEAS_MODEL_ID:
        raise ApiError(503, "Gift ideas are switched off for this app.")
    meta = _get_meta(gid)
    if not meta.get("drawn") or not member.get("gifteeId"):
        raise ApiError(409, "Gift ideas open after names are drawn.")
    if int(member.get("ideasUsed", 0)) >= MAX_IDEAS_PER_PERSON:
        raise ApiError(429, "You've used all your gift idea requests. Time to pick one!")
    giftee = _get_member(gid, member["gifteeId"]) or {}
    extra = _clean(_body(event).get("hint"), "your hint", 200, required=False)
    budget = int(meta.get("budget", 0)) or 500
    prompt = (
        "You help someone in India pick a Secret Santa gift.\n"
        f"Budget: up to Rs {budget}.\n"
        f"Their wishlist: {'; '.join(giftee.get('wishlist', [])) or 'empty'}.\n"
        f"Their note about themselves: {giftee.get('note') or 'none'}.\n"
        f"Extra hint from the Santa: {extra or 'none'}.\n"
        "Suggest 5 thoughtful, specific gift ideas that are easy to buy in India "
        "(online or in a local market) and fit the budget. Keep it warm and practical. "
        "Reply ONLY with a JSON array of objects with keys "
        '"idea" (short name), "why" (one sentence), "price" (approx rupees as a number).'
    )
    global _bedrock
    if _bedrock is None:
        _bedrock = boto3.client("bedrock-runtime")
    try:
        resp = _bedrock.converse(
            modelId=GIFT_IDEAS_MODEL_ID,
            messages=[{"role": "user", "content": [{"text": prompt}]}],
            inferenceConfig={"maxTokens": 700, "temperature": 0.8},
        )
    except ClientError as err:
        print("Bedrock error:", err)
        raise ApiError(503, "Gift ideas are taking a break right now. Try again in a bit.")
    text = "".join(c.get("text", "") for c in resp["output"]["message"]["content"])
    ideas = _parse_ideas(text)
    _table.update_item(
        Key={"pk": f"GROUP#{gid}", "sk": f"MEMBER#{member['memberId']}"},
        UpdateExpression="ADD ideasUsed :one",
        ExpressionAttributeValues={":one": 1},
    )
    left = MAX_IDEAS_PER_PERSON - int(member.get("ideasUsed", 0)) - 1
    return _json(200, {"ideas": ideas, "ideasLeft": left})


def _parse_ideas(text):
    match = re.search(r"\[.*\]", text, re.S)
    if match:
        try:
            raw = json.loads(match.group(0))
            ideas = []
            for i in raw[:5]:
                if isinstance(i, dict) and i.get("idea"):
                    ideas.append({
                        "idea": str(i.get("idea"))[:80],
                        "why": str(i.get("why", ""))[:200],
                        "price": i.get("price") if isinstance(i.get("price"), (int, float)) else None,
                    })
            if ideas:
                return ideas
        except ValueError:
            pass
    lines = [l.strip("-*• ").strip() for l in text.splitlines() if l.strip()]
    return [{"idea": l[:80], "why": "", "price": None} for l in lines[:5]]


# ----- organizer actions

def set_exclusions(event, _params):
    gid, member = _auth(event)
    _require_admin(member)
    meta = _get_meta(gid)
    if meta.get("drawn"):
        raise ApiError(409, "Names are already drawn.")
    pairs = _body(event).get("exclusions") or []
    ids = {m["memberId"] for m in _get_members(gid)}
    clean = []
    for pair in pairs:
        if (not isinstance(pair, list) or len(pair) != 2 or pair[0] == pair[1]
                or pair[0] not in ids or pair[1] not in ids):
            raise ApiError(400, "Each rule must name two different people in this group.")
        key = sorted(pair)
        if key not in clean:
            clean.append(key)
    if len(clean) > 100:
        raise ApiError(400, "That's too many rules.")
    _table.update_item(
        Key={"pk": f"GROUP#{gid}", "sk": "META"},
        UpdateExpression="SET exclusions = :e",
        ExpressionAttributeValues={":e": clean},
    )
    return _json(200, {"exclusions": clean})


def remove_member(event, _params):
    gid, member = _auth(event)
    _require_admin(member)
    meta = _get_meta(gid)
    if meta.get("drawn"):
        raise ApiError(409, "Names are already drawn, so people can't be removed.")
    target = str(_body(event).get("memberId", ""))
    if target == member["memberId"]:
        raise ApiError(400, "You're the organizer, so you can't remove yourself.")
    if not _get_member(gid, target):
        raise ApiError(404, "That person isn't in this group.")
    _table.delete_item(Key={"pk": f"GROUP#{gid}", "sk": f"MEMBER#{target}"})
    exclusions = [p for p in meta.get("exclusions", []) if target not in p]
    _table.update_item(
        Key={"pk": f"GROUP#{gid}", "sk": "META"},
        UpdateExpression="SET exclusions = :e",
        ExpressionAttributeValues={":e": exclusions},
    )
    return _json(200, {"removed": target})


def run_draw(event, _params):
    gid, member = _auth(event)
    _require_admin(member)
    meta = _get_meta(gid)
    if meta.get("drawn"):
        raise ApiError(409, "Names are already drawn.")
    members = _get_members(gid)
    ids = [m["memberId"] for m in members]
    exclusions = [tuple(p) for p in meta.get("exclusions", [])]
    try:
        assignment = make_draw(ids, exclusions)
    except DrawError as err:
        raise ApiError(400, str(err))
    santa_of = {r: g for g, r in assignment.items()}

    # All-or-nothing write: the group is marked drawn and every person gets
    # their match in one DynamoDB transaction, so a draw can't half-happen.
    actions = [{
        "Update": {
            "TableName": TABLE_NAME,
            "Key": {"pk": f"GROUP#{gid}", "sk": "META"},
            "UpdateExpression": "SET drawn = :t, drawnAt = :at",
            "ConditionExpression": "drawn = :f",
            "ExpressionAttributeValues": {":t": True, ":f": False, ":at": _now_iso()},
        }
    }]
    for mid in ids:
        actions.append({
            "Update": {
                "TableName": TABLE_NAME,
                "Key": {"pk": f"GROUP#{gid}", "sk": f"MEMBER#{mid}"},
                "UpdateExpression": "SET gifteeId = :g, santaId = :s",
                "ConditionExpression": "attribute_exists(pk)",
                "ExpressionAttributeValues": {":g": assignment[mid], ":s": santa_of[mid]},
            }
        })
    busy_msg = "The group changed while drawing (someone joined or left). Please try again."
    if STORAGE == "s3":
        try:
            _table.transact_updates(actions)
        except RuntimeError:
            raise ApiError(409, busy_msg)
    else:
        try:
            _dynamodb.meta.client.transact_write_items(TransactItems=actions)
        except ClientError as err:
            if err.response["Error"]["Code"] == "TransactionCanceledException":
                raise ApiError(409, busy_msg)
            raise
    return _json(200, {"drawn": True, "count": len(ids)})


# ---------------------------------------------------------------- router

ROUTES = [
    ("POST", r"/api/groups", create_group),
    ("GET", r"/api/groups/(?P<gid>[0-9a-f]{10})", group_public),
    ("POST", r"/api/groups/(?P<gid>[0-9a-f]{10})/join", join_group),
    ("GET", r"/api/me", me),
    ("PUT", r"/api/me/wishlist", save_wishlist),
    ("POST", r"/api/me/status", set_status),
    ("GET", r"/api/messages", list_messages),
    ("POST", r"/api/messages", send_message),
    ("POST", r"/api/ideas", gift_ideas),
    ("PUT", r"/api/admin/exclusions", set_exclusions),
    ("POST", r"/api/admin/remove", remove_member),
    ("POST", r"/api/admin/draw", run_draw),
]


def handler(event, _context):
    method = event.get("requestContext", {}).get("http", {}).get("method", "GET")
    path = event.get("rawPath", "/")

    if method == "GET" and not path.startswith("/api/"):
        if path in ("/", "/index.html"):
            return {
                "statusCode": 200,
                "headers": {"content-type": "text/html; charset=utf-8", "cache-control": "no-cache"},
                "body": _index_html(),
            }
        return {"statusCode": 404, "headers": {"content-type": "text/plain"}, "body": "Not found"}

    for route_method, pattern, fn in ROUTES:
        match = re.fullmatch(pattern, path)
        if match and route_method == method:
            try:
                return fn(event, match.groupdict())
            except ApiError as err:
                return _json(err.status, {"error": err.message})
            except Exception as err:  # keep the user-facing message friendly
                print("Unhandled error:", repr(err))
                return _json(500, {"error": "Something went wrong on our side. Please try again."})
    return _json(404, {"error": "Not found"})
