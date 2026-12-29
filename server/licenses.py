"""One-time redemption, pairing, proof of possession and online leases."""
import hashlib
import hmac

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
from starlette.responses import FileResponse, PlainTextResponse

from .core import ID, Denied, field, require
from .security import decode, encode, random_id

PAGE_SIZE = 5
DAY = 86400
UPCOMING_DAYS = 14
MAX_PLAN = 36500
MAX_BATCH = 50
HISTORY = (
    "license_issued", "license_redeemed", "pair_requested", "device_paired",
    "device_reset", "admin_device_reset", "license_revoked", "license_updated",
    "license_suspended", "license_resumed", "license_extended",
)
LABEL = r"[^\x00-\x1f\x7f\ud800-\udfff]{0,80}"
NOTES = r"[^\x00-\x08\x0b-\x1f\x7f\ud800-\udfff]{0,1000}"


def admin(c):
    s = c.session()
    require(s["mfa"], 403, "Admin MFA required")
    return s["uid"]


def issue(c, data):
    return issue_keys(c, admin(c), data.get("days"), 1)[0]


def bulk_issue(c, data):
    uid = admin(c)
    count = data.get("count")
    require(type(count) is int and 2 <= count <= MAX_BATCH, 400, "Choose between 2 and 50 keys")
    return {"licenses": issue_keys(c, uid, data.get("days"), count)}


def issue_keys(c, uid, days, count):
    require(type(days) is int and 0 <= days <= MAX_PLAN, 400, "Choose a plan from 0 to 36500 days")
    items = [{"lid": random_id(), "key": random_id()} for _ in range(count)]
    args = [value for item in items for value in (item["lid"], c.keys.digest("license", item["key"]), days)]
    c.db.execute("INSERT INTO licenses(lid,key_hash,days) VALUES " + ",".join(["(?,?,?)"] * count), args)
    c.audit_batch(("license_issued", uid, item["lid"], False) for item in items)
    return items


def license_page(c, data, owner=None):
    page = data.get("page", 1)
    require(type(page) is int and page > 0, 400, "Invalid page")
    prefix = field(data, "prefix", r"[A-Za-z0-9_-]{0,43}") if "prefix" in data else ""
    search = field(data, "search", LABEL) if "search" in data else ""
    search = search.strip()
    status = data.get("status", "all")
    require(status in ("all", "unused", "redeemed", "expired", "revoked", "upcoming", "suspended"),
            400, "Invalid status")

    # Both queries run in one transaction. Restrict the pre-MFA view to the owner's licenses.
    source = """WITH inventory AS (
        SELECT l.lid,l.days,l.uid,l.expires,l.revoked,l.device IS NOT NULL AS paired,l.paused,l.reset_after,
               COALESCE(m.label,'') AS label,COALESCE(m.suspended,0) AS suspended,
               issued.at AS issued_at,COALESCE(issued.ordinal,0) AS issue_order,
               CASE WHEN l.revoked=0 AND l.uid IS NOT NULL AND l.expires>? AND l.expires<=?
                    THEN 1 ELSE 0 END AS upcoming,
               CASE WHEN l.revoked=1 THEN 'revoked'
                    WHEN l.expires<=? THEN 'expired'
                    WHEN m.suspended=1 THEN 'suspended'
                    WHEN l.uid IS NULL THEN 'unused' ELSE 'redeemed' END AS state
        FROM licenses l LEFT JOIN license_metadata m ON m.lid=l.lid
        LEFT JOIN audit issued ON issued.ordinal=(
            SELECT max(ordinal) FROM audit WHERE target=l.lid AND event='license_issued'
        ) WHERE 1=1"""
    args = [c.now, c.now+UPCOMING_DAYS*DAY, c.now]
    if owner is not None:
        source += " AND l.uid=?"
        args.append(owner)
    if prefix:
        source += " AND substr(l.lid,1,?)=?"
        args.extend([len(prefix), prefix])
    if search:
        escaped = search.replace("!", "!!").replace("%", "!%").replace("_", "!_")
        term = "%" + escaped + "%"
        source += " AND (substr(l.lid,1,?)=? OR lower(m.label) LIKE lower(?) ESCAPE '!'"
        args.extend([len(search), search, term])
        if owner is None:
            source += " OR lower(m.notes) LIKE lower(?) ESCAPE '!'"
            args.append(term)
        source += ")"
    source += ") "
    # Locate new keys and support the original 'after' cursor without returning the full list.
    require("focus" not in data or "after" not in data, 400, "Choose one page anchor")
    anchor = "after" if "after" in data else "focus"
    boundary = field(data, anchor) if anchor in data else ""
    comparison = "<=" if anchor == "after" else "<"
    order = c.one("SELECT max(ordinal) FROM audit WHERE target=? AND event='license_issued'", boundary)[0] if boundary else 0
    summary = c.db.execute(source + f"""SELECT state,upcoming,count(*) AS amount,
        count(CASE WHEN issue_order>? OR (issue_order=? AND lid{comparison}?) THEN 1 END) AS preceding
        FROM inventory GROUP BY state,upcoming""", (*args, order or 0, order or 0, boundary))
    counts = {}
    preceding = 0
    for row in summary:
        state, upcoming, amount = row["state"], row["upcoming"], row["amount"]
        counts[state] = counts.get(state, 0) + amount
        counts["all"] = counts.get("all", 0) + amount
        if upcoming:
            counts["upcoming"] = counts.get("upcoming", 0) + amount
        if status in ("all", state) or (status == "upcoming" and upcoming):
            preceding += row["preceding"]
    counts.setdefault("all", 0)
    total = counts.get(status, 0)
    pages = max(1, (total + PAGE_SIZE - 1) // PAGE_SIZE)
    query = source + "SELECT * FROM inventory WHERE 1=1"
    if status == "upcoming":
        query += " AND upcoming=1"
    elif status != "all":
        query += " AND state=?"
        args.append(status)
    if boundary:
        page = preceding // PAGE_SIZE + 1
    page = min(page, pages)
    offset = preceding if anchor == "after" else (page - 1) * PAGE_SIZE
    rows = c.db.execute(query + " ORDER BY issue_order DESC,lid LIMIT ? OFFSET ?", (*args, PAGE_SIZE, offset))
    items = [dict(row) for row in rows]
    for item in items:
        del item["issue_order"]
    return {"licenses": items, "page": page, "pages": pages, "counts": counts,
            "next": items[-1]["lid"] if offset + PAGE_SIZE < total else None}


def inventory(c, data):
    admin(c)
    return license_page(c, data)


def details(c, data):
    admin(c)
    lid = field(data, "lid")
    before = data.get("before", 2**63-1)
    require(type(before) is int and 0 < before < 2**63, 400, "Invalid history cursor")
    row = c.one("""SELECT COALESCE(m.label,'') AS label,COALESCE(m.notes,'') AS notes
                   FROM licenses l LEFT JOIN license_metadata m ON m.lid=l.lid WHERE l.lid=?""", lid)
    require(row, 404, "License not found")
    events = list(c.db.execute(
        "SELECT ordinal,at,event FROM audit WHERE target=? AND ordinal<? AND event IN (" +
        ",".join("?" for _ in HISTORY) + ") ORDER BY ordinal DESC LIMIT 21", (lid, before, *HISTORY)))
    return {**dict(row), "events": [dict(event) for event in events[:20]],
            "next": events[19]["ordinal"] if len(events) > 20 else None}


def update_details(c, data):
    uid, lid = admin(c), field(data, "lid")
    label = field(data, "label", LABEL).strip()
    notes = field(data, "notes", NOTES).strip()
    require(c.one("SELECT 1 FROM licenses WHERE lid=?", lid), 404, "License not found")
    c.db.execute("""INSERT INTO license_metadata(lid,label,notes) VALUES(?,?,?)
                    ON CONFLICT(lid) DO UPDATE SET label=excluded.label,notes=excluded.notes""", (lid, label, notes))
    c.audit("license_updated", uid, lid)
    return {"ok": True}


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


def suspension(c, data):
    uid, lid = admin(c), field(data, "lid")
    suspended = data.get("suspended")
    require(type(suspended) is bool, 400, "Invalid suspension state")
    row = c.one("""SELECT l.revoked,COALESCE(m.suspended,0) AS suspended FROM licenses l
                   LEFT JOIN license_metadata m ON m.lid=l.lid WHERE l.lid=?""", lid)
    require(row, 404, "License not found")
    require(not row["revoked"], 409, "License is revoked")
    if row["suspended"] != suspended:
        c.db.execute("""INSERT INTO license_metadata(lid,suspended) VALUES(?,?)
                        ON CONFLICT(lid) DO UPDATE SET suspended=excluded.suspended""", (lid, int(suspended)))
        if suspended:
            c.db.execute("DELETE FROM leases WHERE lid=?", (lid,))
            c.db.execute("DELETE FROM tickets WHERE subject=? AND purpose IN ('proof','pair','activation')", (lid,))
        c.audit("license_suspended" if suspended else "license_resumed", uid, lid, alert=True)
    return {"ok": True}


def extend(c, data):
    uid, lid = admin(c), field(data, "lid")
    days = data.get("days")
    require(type(days) is int and 1 <= days <= MAX_PLAN, 400, "Invalid number of days")
    row = c.one("SELECT uid,days,expires,revoked FROM licenses WHERE lid=?", lid)
    require(row, 404, "License not found")
    require(not row["revoked"] and row["days"] and (row["uid"] is None or row["expires"] is not None),
            409, "Only non-revoked finite plans can be extended")
    require(row["days"] + days <= MAX_PLAN, 409, "Total plan exceeds 36500 days")
    expires = max(row["expires"], c.now) + days*DAY if row["expires"] is not None else None
    c.db.execute("UPDATE licenses SET days=days+?,expires=? WHERE lid=?", (days, expires, lid))
    c.audit("license_extended", uid, lid)
    return {"ok": True, "expires": expires}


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
                   WHERE key_hash=? AND uid IS NULL AND revoked=0
                   AND NOT EXISTS (SELECT 1 FROM license_metadata WHERE lid=licenses.lid AND suspended=1)
                   RETURNING lid""", uid, c.now, digest)
    require(row, 403, "Invalid or already redeemed license")
    c.audit("license_redeemed", uid, row["lid"])
    return {"lid": row["lid"]}


def active(c, lid):
    row = c.one("""SELECT l.*,COALESCE(m.suspended,0) AS suspended FROM licenses l
                   LEFT JOIN license_metadata m ON m.lid=l.lid WHERE l.lid=?""", lid)
    require(row and row["uid"] == c.service.owner_uid and not row["revoked"] and not row["suspended"]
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


def activatable(c, row):
    require(row and not row["revoked"] and not row["suspended"]
            and (row["uid"] is None or (row["uid"] == c.service.owner_uid and row["device"] and not row["paused"]))
            and (row["expires"] is None or row["expires"] > c.now), 403, "License unavailable")


def activation_challenge(c, data):
    digest = c.keys.digest("license", field(data, "key"))
    row = c.one("""SELECT l.lid,l.uid,l.device,l.expires,l.revoked,l.paused,
                          COALESCE(m.suspended,0) AS suspended
                   FROM licenses l LEFT JOIN license_metadata m ON m.lid=l.lid WHERE l.key_hash=?""", digest)
    activatable(c, row)
    c.limit("activation", row["lid"], 12, 60)
    return PlainTextResponse(row["lid"] + "." + c.ticket("activation", row["lid"], {}, ttl=60))


def client_build(c, data):
    build = data.get("build")
    require(type(build) is int and c.config.minimum <= build <= 2147483647, 426, "Client update required")
    return build


def activate(c, data):
    lid = field(data, "lid")
    nonce = field(data, "nonce")
    build = client_build(c, data)
    public, hardware = (field(data, k) for k in ("public", "hardware"))
    c.consume("activation", nonce, lid)
    row = c.one("""SELECT l.uid,l.device,l.hwid,l.expires,l.revoked,l.paused,
                          COALESCE(m.suspended,0) AS suspended
                   FROM licenses l LEFT JOIN license_metadata m ON m.lid=l.lid WHERE l.lid=?""", lid)
    activatable(c, row)
    proof(c, data, f"activate1.{lid}.{public}.{hardware}.{build}.{nonce}", public)
    hwid = c.keys.digest("hwid", hardware)
    if row["uid"] is not None:
        # A lost response can be retried by the same bound device.
        require(row["device"] == public and row["hwid"] == hwid, 409, "License already redeemed")
        return PlainTextResponse(lid)
    uid = c.service.owner_uid
    require(c.one("SELECT 1 FROM users WHERE uid=?", uid), 503, "Owner account unavailable")
    c.db.execute("""UPDATE licenses SET uid=?,device=?,hwid=?,paused=0,
                    expires=CASE WHEN days>0 THEN ?+days*86400 END WHERE lid=?""", (uid, public, hwid, c.now, lid))
    c.audit_batch((("license_redeemed", uid, lid, False), ("device_paired", uid, lid, False)))
    return PlainTextResponse(lid)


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
    build = client_build(c, data)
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
