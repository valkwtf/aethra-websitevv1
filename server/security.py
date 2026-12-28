"""Domain-separated keys, sealed fields, credentials and audit verification."""
import base64
import hashlib
import hmac
import json
import secrets
from threading import Lock

from cryptography.exceptions import InvalidKey
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.argon2 import Argon2id
from cryptography.hazmat.primitives.kdf.hkdf import HKDF
from cryptography.hazmat.primitives.twofactor.totp import TOTP


def encode(raw):
    return base64.urlsafe_b64encode(raw).decode().rstrip("=")


def decode(value, length=None):
    raw = base64.b64decode(value + "=" * (-len(value) % 4), b"-_", validate=True)
    if encode(raw) != value or (length is not None and len(raw) != length):
        raise ValueError("Invalid encoding")
    return raw


def random_id():
    return secrets.token_urlsafe(32)


# Multiple concurrent Argon2 calls can stall the OpenSSL worker pool. Limit
# memory usage to one 64 MiB job per process, including cold-start hashes.
_argon_lock = Lock()


def password_hash(password):
    with _argon_lock:
        return Argon2id(salt=secrets.token_bytes(16), length=32, iterations=3,
                        lanes=4, memory_cost=65536).derive_phc_encoded(password.encode())


def verify_password(password, encoded):
    try:
        with _argon_lock:
            Argon2id.verify_phc_encoded(password.encode(), encoded)
        return True
    except InvalidKey:
        return False


def check_totp(secret, code, now, previous=-1):
    generator = TOTP(secret, 6, hashes.SHA1(), 30)
    for step in (now // 30, now // 30 - 1, now // 30 + 1):
        if step > previous and hmac.compare_digest(generator.generate(step * 30), code.encode()):
            return step
    return None


class Keys:
    def __init__(self, master, signing_seed=None, field_key=None):
        if len(master) != 32 or (signing_seed is not None and (len(signing_seed) != 32 or master == signing_seed)):
            raise ValueError("Provide two independent 32-byte keys")
        self.signer = Ed25519PrivateKey.from_private_bytes(signing_seed) if signing_seed else None
        self.subkeys = {
            label: HKDF(algorithm=hashes.SHA256(), length=32, salt=None,
                        info=b"aethra/v1/" + label.encode()).derive(master)
            for label in ("owner", "license", "hwid", "token", "limit", "audit", "fields")
        }
        if field_key is not None and (len(field_key) != 32 or field_key in (master, signing_seed)):
            raise ValueError("Field encryption requires an independent 32-byte key")
        self.cipher = AESGCM(field_key if field_key is not None else self.subkeys["fields"])

    def digest(self, label, value):
        return encode(hmac.digest(self.subkeys[label], value.encode(), "sha256"))

    def seal(self, context, raw):
        nonce = secrets.token_bytes(12)
        return nonce + self.cipher.encrypt(nonce, raw, context.encode())

    def open(self, context, data):
        return self.cipher.decrypt(data[:12], data[12:], context.encode())

    def sign(self, payload):
        return payload + "." + encode(self.signer.sign(payload.encode("ascii")))

    def verify(self, token):
        payload, signature = token.rsplit(".", 1)
        self.signer.public_key().verify(decode(signature, 64), payload.encode("ascii"))
        return payload


def audit_tag(keys, previous, ordinal, at, event, subject, target):
    return keys.digest("audit", json.dumps([previous, ordinal, at, event, subject, target],
                                           separators=(",", ":")))


def verify_audit(db, keys):
    previous = ""
    count = 0
    for row in db.execute("SELECT * FROM audit ORDER BY ordinal"):
        count += 1
        if row[0] != count or not hmac.compare_digest(row[-1], audit_tag(keys, previous, *row[:-1])):
            raise ValueError("Audit integrity failure")
        previous = row[-1]
    return count, previous
