import base64
import secrets

from cryptography.exceptions import InvalidSignature
from fido2.webauthn import (
    AttestedCredentialData, AuthenticationResponse, PublicKeyCredentialUserEntity,
    ResidentKeyRequirement, UserVerificationRequirement,
)
from starlette.responses import JSONResponse

from .core import ACCESS, PASSWORD, REFRESH, USERNAME, Denied, field, require
from .security import check_totp, decode, random_id, verify_password

UV = UserVerificationRequirement.REQUIRED


def issue_session(c, uid, mfa, previous=None):
    require(uid == c.service.owner_uid)
    access, refresh = random_id(), random_id()
    if previous:
        sid, expires = previous["sid"], previous["expires"]
        c.db.execute("UPDATE refresh SET used=1 WHERE digest=?", (c.token_hash(c.cookies[REFRESH]),))
        c.db.execute("UPDATE sessions SET access=?, access_until=? WHERE sid=?",
                     (c.token_hash(access), c.now+300, sid))
    else:
        sid = random_id()
        expires = c.now + 3600
        c.db.execute("INSERT INTO sessions VALUES(?,?,?,?,?,?,?,?)",
                     (sid, uid, c.token_hash(access), c.now+300, expires, c.now, int(mfa), int(mfa)))
        c.audit("login", uid, "mfa" if mfa else "password")
    c.db.execute("INSERT INTO refresh(digest,sid) VALUES(?,?)", (c.token_hash(refresh), sid))
    response = JSONResponse({"ok": True})
    for name, value, ttl in [(ACCESS, access, min(expires-c.now, 300)), (REFRESH, refresh, expires-c.now)]:
        response.set_cookie(name, value, max_age=ttl, path="/", secure=True, httponly=True, samesite="strict")
    return response


def refresh(c, data):
    session = c.session(refresh=True)
    return issue_session(c, session["uid"], session["mfa"], session)


def logout(c, data):
    session = c.session()
    uid = session["uid"]
    if data.get("everywhere") is True:
        c.revoke_user(uid)
        c.db.execute("UPDATE licenses SET paused=1 WHERE uid=?", (uid,))
        c.audit("sessions_revoked", uid)
    else:
        c.db.execute("DELETE FROM sessions WHERE sid=?", (session["sid"],))
    response = JSONResponse({"ok": True})
    for name in (ACCESS, REFRESH):
        response.delete_cookie(name, secure=True, httponly=True, samesite="strict")
    return response


def credentials(c, uid):
    return [AttestedCredentialData(r[0]) for r in c.db.execute(
        "SELECT credential FROM passkeys WHERE uid=?", (uid,))]


def login(c, data):
    username = field(data, "username", USERNAME)
    password = field(data, "password", PASSWORD)
    index = c.keys.digest("owner", "login:" + username)
    c.limit("login", index, 10, 300)
    if not verify_password(password, c.service.password_hash) or username != c.config.username:
        c.audit("login_denied", index)
        raise Denied(403, "Invalid credentials")
    uid = c.service.owner_uid
    user = c.one("SELECT totp FROM users WHERE uid=?", uid)
    if not user:
        require(not c.config.admin, 503, "Configured owner account is missing")
        # Reuse the existing schema. Credentials come exclusively from server settings.
        c.db.execute("""INSERT INTO users(uid,email_hash,email,password) VALUES(?,?,?,'!')
                        ON CONFLICT(uid) DO NOTHING""",
                     (uid, index, c.keys.seal("email:"+uid, username.encode())))
        user = c.one("SELECT totp FROM users WHERE uid=?", uid)
    keys = credentials(c, uid)
    if not keys and not user["totp"]:
        return issue_session(c, uid, False)
    options, state = None, {}
    if keys:
        request, state = c.service.fido.authenticate_begin(credentials=keys, user_verification=UV)
        options = dict(request)["publicKey"]
    return {"ticket": c.ticket("login", uid, state, 120), "totp": bool(user["totp"]), "options": options}


def mfa(c, data):
    uid, state = c.consume("login", field(data, "ticket"), c.service.owner_uid)
    c.limit("mfa", uid, 6, 300)
    user = c.one("SELECT * FROM users WHERE uid=?", uid)
    if "credential" in data and state:
        try:
            response = AuthenticationResponse.from_dict(data["credential"])
            handle = response.response.user_handle
            require(handle is None or handle == decode(uid))
            key = c.service.fido.authenticate_complete(state, credentials(c, uid), response)
            count = response.response.authenticator_data.counter
        except (ValueError, KeyError, TypeError, IndexError, AttributeError, InvalidSignature):
            c.audit("passkey_denied", uid, alert=True)
            raise Denied()
        previous = c.one("SELECT counter FROM passkeys WHERE id=?", key.credential_id)[0]
        if (previous or count) and count <= previous:
            c.audit("passkey_counter_anomaly", uid, alert=True)
            raise Denied()
        c.db.execute("UPDATE passkeys SET counter=? WHERE id=?", (count, key.credential_id))
    else:
        require(user["totp"])
        step = check_totp(c.keys.open("totp:"+uid, user["totp"]), field(data, "code", r"[0-9]{6}"),
                          c.now, user["last_step"])
        if step is None:
            c.audit("totp_denied", uid, alert=True)
            raise Denied(403, "Incorrect or already used code")
        c.db.execute("UPDATE users SET last_step=? WHERE uid=?", (step, uid))
    return issue_session(c, uid, True)


def enroll(c, data):
    session = c.session()
    uid = session["uid"]
    c.limit("enroll", uid, 6, 300)
    user = c.one("SELECT * FROM users WHERE uid=?", uid)
    require(verify_password(field(data, "password", PASSWORD), c.service.password_hash))
    kind = field(data, "kind", "totp|passkey")
    keys = credentials(c, uid)
    require(session["mfa"] or (not user["totp"] and not keys))
    if kind == "totp":
        require(not user["totp"])
        secret = base64.b32encode(secrets.token_bytes(32)).decode().rstrip("=")
        result = {"secret": secret}
        state = secret
    else:
        require(len(keys) < 10)
        username = c.config.username
        options, state = c.service.fido.register_begin(
            PublicKeyCredentialUserEntity(id=decode(uid), name=username, display_name=username),
            credentials=keys, user_verification=UV, resident_key_requirement=ResidentKeyRequirement.PREFERRED)
        result = {"options": dict(options)["publicKey"]}
    result["ticket"] = c.ticket("enroll-"+kind, uid, [session["sid"], state], 180)
    return result


def confirm(c, data):
    session = c.session()
    uid = session["uid"]
    kind = field(data, "kind", "totp|passkey")
    _, (sid, state) = c.consume("enroll-"+kind, field(data, "ticket"), uid)
    require(sid == session["sid"])
    if kind == "totp":
        secret = base64.b32decode(state + "=" * (-len(state) % 8))
        step = check_totp(secret, field(data, "code", "[0-9]{6}"), c.now)
        require(step is not None, 403, "Invalid authenticator code")
        c.db.execute("UPDATE users SET totp=?,last_step=? WHERE uid=?",
                     (c.keys.seal("totp:"+uid, secret), step, uid))
    else:
        try:
            reg = c.service.fido.register_complete(state, data["credential"])
            key = reg.credential_data
            require(len(key.credential_id) <= 1023)
        except (ValueError, KeyError, TypeError, IndexError, AttributeError, InvalidSignature):
            raise Denied()
        require(not c.one("SELECT 1 FROM passkeys WHERE id=?", key.credential_id))
        c.db.execute("INSERT INTO passkeys VALUES(?,?,?,?)",
                     (key.credential_id, uid, bytes(key), reg.counter))
    c.revoke_user(uid)
    c.audit("factor_added", uid, kind, alert=True)
    return {"ok": True}


def me(c, data):
    session = c.session()
    uid = session["uid"]
    user = c.one("SELECT * FROM users WHERE uid=?", uid)
    licenses = c.db.execute("""SELECT lid,days,expires,revoked,device IS NOT NULL AS paired,paused,reset_after
                               FROM licenses WHERE uid=?""", (uid,))
    return {"uid": uid, "username": c.config.username,
            "totp": bool(user["totp"]), "passkeys": len(credentials(c, uid)),
            "admin": bool(session["mfa"]),
            "licenses": [dict(row) for row in licenses]}
