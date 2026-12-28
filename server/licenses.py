"""One-time redemption, pairing, proof of possession and online leases."""
import hashlib
import hmac

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
from starlette.responses import FileResponse, PlainTextResponse

from .core import ID, Denied, field, require
from .security import decode, encode, random_id

PAGE_SIZE = 5


def admin(c):
    s = c.session()
    require(s["mfa"], 403, "Admin MFA required")
    return s["uid"]


def issue(c, data):
    uid = admin(c)
    days = data.get("days")
    require(type(days) is int and days in (30, 90, 0), 400, "Invalid plan")
    key, lid = random_id(), random_id()
    c.db.execute("INSERT INTO licenses(lid,key_hash,days) VALUES(?,?,?)",
                 (lid, c.keys.digest("license", key), days))
    c.audit("license_issued", uid, lid)
    return {"lid": lid, "key": key}


def license_page(c, data, owner=None):
    page = data.get("page", 1)
    require(type(page) is int and page > 0, 400, "Invalid page")
    prefix = field(data, "prefix", r"[A-Za-z0-9_-]{0,43}") if "prefix" in data else ""
    status = data.get("status", "all")
    require(status in ("all", "unused", "redeemed", "expired", "revoked"), 400, "Invalid status")

    # Both queries run in one transaction. Restrict the pre-MFA view to the owner's licenses.
    source = """WITH inventory AS (
        SELECT lid,days,uid,expires,revoked,device IS NOT NULL AS paired,paused,reset_after,
               CASE WHEN revoked=1 THEN 'revoked'
                    WHEN expires<=? THEN 'expired'
                    WHEN uid IS NULL THEN 'unused' ELSE 'redeemed' END AS state
        FROM licenses WHERE 1=1"""
    args = [c.now]
    if owner is not None:
        source += " AND uid=?"
        args.append(owner)
    if prefix:
        source += " AND substr(lid,1,?)=?"
        args.extend([len(prefix), prefix])
    source += ") "
    # Locate new keys and support the original 'after' cursor without returning the full list.
    require("focus" not in data or "after" not in data, 400, "Choose one page anchor")
    anchor = "after" if "after" in data else "focus"
    boundary = field(data, anchor) if anchor in data else ""
    comparison = "<=" if anchor == "after" else "<"
    summary = c.db.execute(source + f"""SELECT state,count(*) AS amount,
        count(CASE WHEN lid{comparison}? THEN 1 END) AS preceding
        FROM inventory GROUP BY state""", (*args, boundary))
    counts = {}
    preceding = 0
    for row in summary:
        counts[row["state"]] = row["amount"]
        if status in ("all", row["state"]):
            preceding += row["preceding"]
    counts["all"] = sum(counts.values())
    total = counts.get(status, 0)
    pages = max(1, (total + PAGE_SIZE - 1) // PAGE_SIZE)
    query = source + "SELECT * FROM inventory WHERE 1=1"
    if status != "all":
        query += " AND state=?"
        args.append(status)
    if boundary:
        page = preceding // PAGE_SIZE + 1
    page = min(page, pages)
    offset = preceding if anchor == "after" else (page - 1) * PAGE_SIZE
    rows = c.db.execute(query + " ORDER BY lid LIMIT ? OFFSET ?", (*args, PAGE_SIZE, offset))
    items = [dict(row) for row in rows]
    return {"licenses": items, "page": page, "pages": pages, "counts": counts,
            "next": items[-1]["lid"] if offset + PAGE_SIZE < total else None}


def inventory(c, data):
    admin(c)
    return license_page(c, data)


def reset_device(c, data):
    uid, lid = admin(c), field(data, "lid")
    row = c.one("SELECT uid,device,revoked FROM licenses WHERE lid=?", lid)
    require(row, 404, "License not found")
    require(row["uid"] == uid and row["device"] and not row["revoked"],
            409, "No active paired device")
    unbind(c, lid)
    c.db.execute("UPDATE licenses SET reset_after=? WHERE lid=?", (c.now+c.config.cooldown, lid))
    c.audit("admin_device_reset", uid, lid, alert=True)
    return {"ok": True}


def unbind(c, lid):
    c.db.execute("DELETE FROM leases WHERE lid=?", (lid,))
    c.db.execute("DELETE FROM tickets WHERE subject=?", (lid,))
    c.db.execute("UPDATE licenses SET device=NULL, hwid=NULL WHERE lid=?", (lid,))


def revoke(c, data):
    uid, lid = admin(c), field(data, "lid")
    require(c.one("SELECT 1 FROM licenses WHERE lid=?", lid), 404)
    c.db.execute("UPDATE licenses SET revoked=1 WHERE lid=?", (lid,))
    unbind(c, lid)
    c.audit("license_revoked", uid, lid, alert=True)
    return {"ok": True}


def redeem(c, data):
    uid = c.session()["uid"]
    c.limit("redeem", uid, 8, 300)
    digest = c.keys.digest("license", field(data, "key"))
    row = c.one("""UPDATE licenses SET uid=?, expires=CASE WHEN days>0 THEN ?+days*86400 END
                   WHERE key_hash=? AND uid IS NULL AND revoked=0 RETURNING lid""", uid, c.now, digest)
    require(row, 403, "Invalid or already redeemed license")
    c.audit("license_redeemed", uid, row["lid"])
    return {"lid": row["lid"]}


def active(c, lid):
    row = c.one("SELECT * FROM licenses WHERE lid=?", lid)
    require(row and row["uid"] == c.service.owner_uid and not row["revoked"]
            and (row["expires"] is None or row["expires"] > c.now), 403, "License unavailable")
    return row


def pair(c, data):
    uid, lid = c.session()["uid"], field(data, "lid")
    row = active(c, lid)
    require(not row["device"] or row["paused"], 409, "Reset the old device first")
    c.db.execute("DELETE FROM tickets WHERE purpose='pair' AND subject=?", (lid,))
    code = c.ticket("pair", lid, {})
    c.audit("pair_requested", uid, lid)
    return {"code": lid + "." + code}


def reset(c, data):
    uid, lid = c.session()["uid"], field(data, "lid")
    row = active(c, lid)
    require(row["device"] and row["reset_after"] <= c.now, 409, "Device reset unavailable")
    unbind(c, lid)
    c.db.execute("UPDATE licenses SET reset_after=? WHERE lid=?", (c.now+c.config.cooldown, lid))
    c.audit("device_reset", uid, lid, alert=True)
    return {"ok": True}


def challenge(c, data):
    lid = field(data, "lid")
    active(c, lid)
    return PlainTextResponse(c.ticket("proof", lid, {}, ttl=60))


def proof(c, data, payload, public):
    try:
        Ed25519PublicKey.from_public_bytes(decode(public, 32)).verify(
            decode(field(data, "signature", r"[A-Za-z0-9_-]{86}"), 64), payload.encode("ascii"))
    except (InvalidSignature, ValueError):
        c.audit("bad_device_signature", target=data["lid"], alert=True)
        raise Denied()


def nonce(c, data, lid):
    value = field(data, "nonce")
    try:
        c.consume("proof", value, lid)
    except Denied:
        c.audit("stale_or_replayed_nonce", target=lid, alert=True)
        raise
    return value


def lease(c, data):
    lid = field(data, "lid")
    row = active(c, lid)
    challenge_id = nonce(c, data, lid)
    public, hardware, run = (field(data, k) for k in ("public", "hardware", "run"))
    build = data.get("build")
    require(type(build) is int and c.config.minimum <= build <= 2147483647, 426, "Client update required")
    pair_code = field(data, "pair", ID + "|")
    pair_hash = encode(hashlib.sha256(pair_code.encode()).digest())
    proof(c, data, f"proof1.{lid}.{public}.{hardware}.{run}.{build}.{challenge_id}.{pair_hash}", public)
    hwid = c.keys.digest("hwid", hardware)
    if row["device"] and (row["device"] != public or row["hwid"] != hwid):
        c.audit("device_mismatch", row["uid"], lid, alert=True)
        raise Denied()
    if not row["device"] or row["paused"]:
        c.consume("pair", pair_code, lid)
        c.db.execute("UPDATE licenses SET device=?,hwid=?,paused=0 WHERE lid=?", (public, hwid, lid))
        c.audit("device_paired", row["uid"], lid)
    else:
        require(not pair_code, 409, "Device already paired")
    # A running client keeps its run ID in RAM and renews the same slot.
    count = c.one("SELECT count(*) FROM leases WHERE lid=? AND run!=? AND expires>?", lid, run, c.now)[0]
    if count >= c.config.max_sessions:
        c.audit("session_limit", row["uid"], lid, alert=True)
        raise Denied(409, "Client session limit reached")
    until = min(c.now+300, row["expires"] or c.now+300)
    token = c.keys.sign(f"lease1.{lid}.{public}.{run}.{build}.{c.now}.{until}.{challenge_id}")
    c.db.execute("""INSERT INTO leases VALUES(?,?,?,?,?)
                    ON CONFLICT(lid,run) DO UPDATE SET expires=excluded.expires,
                    build=excluded.build, token_hash=excluded.token_hash""",
                 (lid, run, until, build, c.token_hash(token)))
    return PlainTextResponse(token)


def premium(c, data):
    lid = field(data, "lid")
    row = active(c, lid)
    challenge_id = nonce(c, data, lid)
    token = field(data, "token", r"[A-Za-z0-9_.-]{1,600}")
    try:
        kind, license_id, public, run, build, start, end, _ = c.keys.verify(token).split(".")
        require(kind == "lease1" and license_id == lid and row["device"] == public and not row["paused"]
                and int(build) >= c.config.minimum and int(start) <= c.now < int(end))
    except (ValueError, InvalidSignature):
        raise Denied()
    current = c.one("SELECT * FROM leases WHERE lid=? AND run=? AND expires>?", lid, run, c.now)
    require(current and hmac.compare_digest(current["token_hash"], c.token_hash(token)))
    proof(c, data, f"premium1.{token}.{challenge_id}", public)
    if c.service.storage:
        return c.service.storage.download("premium.zip", min(30, int(end) - c.now))
    folder = c.config.releases
    require(folder and (folder / "premium.zip").is_file(), 503, "Premium content unavailable")
    return FileResponse(folder / "premium.zip", media_type="application/zip")
