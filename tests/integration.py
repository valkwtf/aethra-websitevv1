"""Loopback-only test harness. All keys and test data are temporary."""
import os
import secrets
import shutil
import socket
import ssl
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

import uvicorn
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat

from server.app import create_app
from server.core import Settings
from server.security import Keys, random_id, encode


def run(*args, **kwargs):
    subprocess.run(args, check=True, timeout=60, **kwargs)


def java_tool(name, module, *args):
    command = [name] if shutil.which(name) else ["java", "-m", module]
    run(*command, *args)


def fixture(td, origin):
    keys = Keys(os.urandom(32), os.urandom(32))
    settings = Settings(td / "db", origin, keys, 7, "test-owner", releases=td)
    password = random_id()
    (td/"password").write_text(password)
    app = create_app(settings, password)
    uid, lid = app.state.service.owner_uid, random_id()
    with app.state.service.transaction({}) as c:
        c.db.execute("INSERT INTO users(uid,email_hash,email,password) VALUES(?,?,?,?)",
                     (uid, random_id(), b"", "!"))
        c.db.execute("INSERT INTO licenses(lid,key_hash,days,uid) VALUES(?,?,0,?)", (lid, random_id(), uid))
        (td/"pair").write_text(lid+"."+c.ticket("pair", lid, {}))
        activation_key = random_id()
        c.db.execute("INSERT INTO licenses(lid,key_hash,days) VALUES(?,?,30)",
                     (random_id(), keys.digest("license", activation_key)))
        (td/"activation").write_text(activation_key)
    (td/"issuer.der").write_bytes(keys.signer.public_key().public_bytes(Encoding.DER, PublicFormat.SubjectPublicKeyInfo))
    (td/"premium.zip").write_bytes(os.urandom(512))
    return app


def prepare_jar(td):
    classes = td / "classes"
    classes.mkdir()
    java_tool("javac", "jdk.compiler/com.sun.tools.javac.Main", "-d", classes,
              *Path("client").glob("*.java"), "tests/Integration.java")
    java_tool("jar", "jdk.jartool/sun.tools.jar.Main", "--create", "--file", td/"input.jar",
              "-C", classes, "aethra")
    signing = Ed25519PrivateKey.generate()
    (td/"release.der").write_bytes(signing.public_key().public_bytes(Encoding.DER, PublicFormat.SubjectPublicKeyInfo))
    env = dict(os.environ, SIGN_ALIAS="test", KEYSTORE=str(td/"sign.p12"),
               STOREPASS=secrets.token_urlsafe(24), RELEASE_SEED=encode(signing.private_bytes_raw()))
    common = ["-alias", "test", "-keystore", env["KEYSTORE"], "-storepass:env", "STOREPASS"]
    run("keytool", "-genkeypair", *common, "-keyalg", "RSA", "-keysize", "3072",
        "-dname", "CN=integration", "-validity", "365", "-ext", "KU=digitalSignature", env=env)
    run("keytool", "-exportcert", *common, "-file", td/"cert.der", env=env)
    if not shutil.which("jarsigner"):
        tool = td / "jarsigner"
        tool.write_text('#!/bin/sh\nexec java -m jdk.jartool/sun.security.tools.jarsigner.Main "$@"\n')
        tool.chmod(0o700)
        env["PATH"] = str(td) + os.pathsep + env["PATH"]
    run("sh", "client/sign-release.sh", td/"input.jar", td/"release", "7", "7", env=env)
    for name in ("client.jar", "manifest"):
        (td/"release"/name).rename(td/name)


def main(td):
    run("openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "1",
        "-keyout", td/"tls.key", "-out", td/"tls.pem", "-subj", "/CN=localhost",
        "-addext", "subjectAltName=DNS:localhost", stderr=subprocess.DEVNULL)
    password = secrets.token_urlsafe(24)
    run("keytool", "-importcert", "-noprompt", "-file", td/"tls.pem", "-keystore",
        td/"trust.p12", "-storepass", password, "-alias", "loopback")
    prepare_jar(td)
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
        origin = f"https://localhost:{port}"
        app = fixture(td, origin)
        cfg = uvicorn.Config(app, ssl_certfile=str(td/"tls.pem"), ssl_keyfile=str(td/"tls.key"),
                             proxy_headers=False, access_log=False)
        cfg.load()
        cfg.ssl.minimum_version = ssl.TLSVersion.TLSv1_3
        server = uvicorn.Server(cfg)
        thread = threading.Thread(target=server.run, kwargs={"sockets":[sock]}, daemon=True)
        thread.start()
        try:
            for _ in range(100):
                if server.started:
                    break
                time.sleep(0.05)
            assert server.started
            legacy = ssl.create_default_context(cafile=str(td/"tls.pem"))
            legacy.maximum_version = ssl.TLSVersion.TLSv1_2
            with socket.create_connection(("127.0.0.1", port), timeout=3) as raw:
                try:
                    legacy.wrap_socket(raw, server_hostname="localhost")
                    raise AssertionError("TLS 1.2 accepted")
                except ssl.SSLCertVerificationError:
                    raise
                except (ssl.SSLError, ConnectionResetError):
                    pass
            run("java", "-Djavax.net.ssl.trustStore="+str(td/"trust.p12"),
                "-Djavax.net.ssl.trustStorePassword="+password, "-cp", td/"classes", "Integration", td, origin)
            if "--browser" in sys.argv:
                run("node", "tests/browser.cjs", origin, td)
        finally:
            server.should_exit = True
            thread.join(5)


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as folder:
        main(Path(folder).resolve())
