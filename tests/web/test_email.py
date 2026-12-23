"""Email settings, sending and the password reset journey, against a pretend mail server."""

import base64
import datetime
import ipaddress
import json
import re
import socketserver
import ssl
import threading
import time

import pytest
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from flask import Flask, jsonify
from flask_security import Security, SQLAlchemySessionUserDatastore, hash_password, login_user, verify_password
from flask_wtf.csrf import CSRFProtect
from sqlalchemy import event

from Web.api import login_rate_limit
from Web.api.app_setup import configure_api
from Web.database import db
from Web.models import GlobalSettings, Role, RolesUsers, User
from Web.page_system.admin_operations import email as ops
from Web.security import init_security
from Web.services import mail


class MailServer(socketserver.ThreadingTCPServer):
    allow_reuse_address = daemon_threads = True

    def __init__(self):
        self.messages, self.refuse, self.logins, self.tls, self.tls_first = [], None, [], None, False
        super().__init__(("127.0.0.1", 0), MailSession)


class MailSession(socketserver.StreamRequestHandler):
    def encrypt(self):
        self.request = self.server.tls.wrap_socket(self.request, server_side=True)
        self.setup()

    def handle(self):
        def say(text):
            self.wfile.write(text.encode() + b"\r\n")

        try:
            if self.server.tls_first:
                self.encrypt()
            self.talk(say)
        except (ssl.SSLError, ConnectionError):
            pass  # the sender did not trust the certificate and hung up

    def talk(self, say):
        say("220 test")
        while line := self.rfile.readline().decode().strip():
            command = line.split()[0].upper()
            if command == self.server.refuse:
                say("550 no")
            elif command == "EHLO":
                say("250-test")
                say("250-STARTTLS")
                say("250 AUTH PLAIN")
            elif command == "STARTTLS":
                say("220 go")
                self.encrypt()
            elif command == "AUTH":
                self.server.logins.append(base64.b64decode(line.split()[2]).decode().split("\0")[1:])
                say("235 ok" if self.server.logins[-1] == ["wms", "p@ss word"] else "535 no")
            elif command == "DATA":
                say("354 go")
                body = b""
                while not body.endswith(b"\r\n.\r\n"):
                    body += self.rfile.readline()
                self.server.messages.append(body.decode())
                say("250 ok")
            elif command == "QUIT":
                say("221 bye")
                return
            else:
                say("250 ok")


@pytest.fixture
def mail_server():
    with MailServer() as server:
        threading.Thread(target=server.serve_forever, daemon=True).start()
        yield server
        server.shutdown()


@pytest.fixture
def certificate(tmp_path):
    key = ec.generate_private_key(ec.SECP256R1())
    name = x509.Name([x509.NameAttribute(x509.NameOID.COMMON_NAME, "test")])
    now = datetime.datetime.now(datetime.timezone.utc)
    made = (
        x509.CertificateBuilder().subject_name(name).issuer_name(name).public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - datetime.timedelta(days=1)).not_valid_after(now + datetime.timedelta(days=1))
        .add_extension(x509.SubjectAlternativeName([x509.IPAddress(ipaddress.ip_address("127.0.0.1"))]), False)
        .sign(key, hashes.SHA256())
    )
    path = tmp_path / "mail.pem"
    path.write_bytes(
        key.private_bytes(
            serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()
        ) + made.public_bytes(serialization.Encoding.PEM)
    )
    return path


@pytest.fixture
def app(tmp_path):
    app = Flask("Web.app", root_path=str(__import__("pathlib").Path(mail.__file__).parents[1]))
    app.config.update(
        TESTING=True, SECRET_KEY="first-key", SECURITY_PASSWORD_SALT="salt", WTF_CSRF_ENABLED=False,
        SQLALCHEMY_DATABASE_URI=f"sqlite:///{tmp_path}/main.db", SQLALCHEMY_TRACK_MODIFICATIONS=False,
        SECURITY_RECOVERABLE=True, SECURITY_RETURN_GENERIC_RESPONSES=True, RATELIMIT_STORAGE_URI="memory://",
        SECURITY_EMAIL_VALIDATOR_ARGS={"check_deliverability": False}, SECURITY_RESET_PASSWORD_WITHIN="2 hours",
    )
    db.init_app(app)
    Security(app, SQLAlchemySessionUserDatastore(db.session, User, Role), mail_util_cls=mail.WarehouseMailUtil)
    init_security(app)
    login_rate_limit.init_app(app)
    configure_api(app, CSRFProtect(app))

    @app.get("/test/login/<name>")
    def sign_in(name):
        login_user(User.query.filter_by(email=f"{name}@example.com").one())
        return jsonify(ok=True)

    with app.app_context():
        event.listen(db.engine, "connect", lambda c, _: c.execute(f"ATTACH '{tmp_path}/engine.db' AS engine"))
        event.listen(db.engine, "connect", lambda c, _: c.create_function("set_config", 3, lambda *a: ""))
        tables = [Role.__table__, User.__table__, RolesUsers.__table__, GlobalSettings.__table__]
        db.metadata.create_all(db.engine, tables=tables)
        for name in ("admin", "picker"):
            db.session.add(User(
                email=f"{name}@example.com", password=hash_password("old-password"), active=True,
                fs_uniquifier=name, handset_token=f"token-{name}", force_password_change=name == "picker",
                roles=[Role(name=name)],
            ))
        db.session.commit()
        login_rate_limit.limiter.reset()
    yield app
    with app.app_context():
        db.session.remove()
        db.engine.dispose()


def form(port_number, **changes):
    return {
        "host": "127.0.0.1", "port": str(port_number), "security": "NONE", "username": "", "password": "",
        "from_address": "wms@example.com", "from_name": "Warehouse", "test_to": "admin@example.com", **changes,
    }


@pytest.fixture
def as_admin(app, monkeypatch):
    monkeypatch.setattr(ops, "_require_admin", lambda: None)
    with app.app_context():
        yield


def wait_for(check):
    for _ in range(100):
        if result := check():
            return result
        time.sleep(0.05)
    raise AssertionError("nothing happened within five seconds")


def problem(app):
    with app.app_context():
        row = mail._row(mail.PROBLEM_KEY)
        return row and row.value


def test_a_user_resets_their_password_from_the_email(app, mail_server):
    client = app.test_client()
    # Email is off: no form, and asking anyway neither fails nor sends.
    assert b"cannot send email yet" in client.get("/reset").data
    assert client.post("/reset", data={"email": "picker@example.com"}).status_code == 200
    assert client.get("/api/session/branding").json["password_reset"] is False

    with app.app_context():
        mail.save_settings(ops._complete_settings(form(mail_server.server_address[1])))
    assert client.get("/api/session/branding").json["password_reset"] is True
    assert b"Send reset link" in client.get("/reset").data

    unknown = client.post("/reset", data={"email": "nobody@example.com"})
    known = client.post("/reset", data={"email": "picker@example.com"})
    strip = lambda page, name: page.get_data(as_text=True).replace(name, "")  # noqa: E731
    assert strip(unknown, "nobody@example.com") == strip(known, "picker@example.com")

    wait_for(lambda: mail_server.messages)
    assert len(mail_server.messages) == 1
    text = mail_server.messages[0]
    assert "To: picker@example.com" in text and "From: Warehouse <wms@example.com>" in text
    path = re.search(r"/reset/[\w.\-]+", text.replace("=\r\n", "")).group(0)

    assert b"Choose a new password" in client.get(path).data
    mismatch = client.post(path, data={"password": "brand-new-1", "password_confirm": "different"})
    assert mismatch.status_code == 200 and b"Choose a new password" in mismatch.data
    assert client.post(path, data={"password": "brand-new-1", "password_confirm": "brand-new-1"}).status_code == 302
    with app.app_context():
        user = User.query.filter_by(email="picker@example.com").one()
        assert verify_password("brand-new-1", user.password)
        assert user.force_password_change is False
        assert user.handset_token is None
    # The link works once.
    assert client.get(path).status_code == 302
    wait_for(lambda: len(mail_server.messages) == 2)
    assert "was changed" in mail_server.messages[1]


def test_reset_requests_are_limited(app):
    client = app.test_client()
    codes = [client.post("/reset", data={"email": "picker@example.com"}).status_code for _ in range(6)]
    assert codes == [200] * 5 + [429]


def test_a_failed_reset_email_is_shown_to_the_administrator(app, mail_server):
    with app.app_context():
        mail.save_settings(ops._complete_settings(form(mail_server.server_address[1])))
    mail_server.refuse = "RCPT"
    client = app.test_client()
    assert client.post("/reset", data={"email": "picker@example.com"}).status_code == 200
    assert "would not accept the address picker@example.com" in wait_for(lambda: problem(app))
    mail_server.refuse = None
    client.post("/reset", data={"email": "picker@example.com"})
    wait_for(lambda: not problem(app))


def test_a_working_test_is_saved(as_admin, mail_server):
    assert ops.test_and_save(form(mail_server.server_address[1]), "test") == {"to": "admin@example.com"}
    assert "Email is working" in mail_server.messages[0]
    assert mail.is_ready()
    assert ops.turn_off({}, "test") == {"status": "off"}
    assert not mail.is_ready()


def test_a_failed_test_is_explained_and_not_saved(as_admin, mail_server):
    port = mail_server.server_address[1]
    mail_server.shutdown()
    mail_server.server_close()
    with pytest.raises(ValueError, match=f"Could not connect to 127.0.0.1 on port {port}"):
        ops.test_and_save(form(port), "test")
    assert not mail.is_ready()


def test_password_is_encrypted_and_only_reused_for_the_same_server(as_admin, app):
    secure = {"security": "STARTTLS", "username": "wms"}
    ops.save(form(587, **secure, password="p@ss word"), "test")
    stored = mail._row(mail.SETTINGS_KEY).value
    assert "p@ss word" not in stored
    assert mail._password(json.loads(stored)) == "p@ss word"

    ops.save(form(465, **{**secure, "security": "SSL"}), "test")
    assert mail._password(mail.load_settings()) == "p@ss word"
    for change in ({"host": "mail.attacker.example"}, {"username": "other"}):
        with pytest.raises(ValueError, match="Enter the password"):
            ops.save(form(587, **{**secure, **change}), "test")
    assert mail.load_settings()["host"] == "127.0.0.1"

    app.config["SECRET_KEY"] = "second-key"
    with pytest.raises(mail.MailError, match="Enter it again"):
        mail._password(mail.load_settings())


@pytest.mark.parametrize("change, message", [
    ({"host": ""}, "Mail server must be"),
    ({"host": "https://smtp.example.com"}, "Mail server must be"),
    ({"port": "0"}, "Port must be"),
    ({"port": "abc"}, "Port must be"),
    ({"security": "none"}, "Choose the connection"),
    ({"from_address": "warehouse"}, "Sender address must be"),
    ({"from_name": "A\nBcc: x@example.com"}, "one line"),
])
def test_bad_settings_are_refused(as_admin, change, message):
    with pytest.raises(ValueError, match=message):
        ops.save(form(25, **change), "test")
    assert not mail.is_ready()


@pytest.mark.parametrize("security", ["STARTTLS", "SSL"])
def test_encrypted_mail_servers(as_admin, mail_server, certificate, monkeypatch, security):
    mail_server.tls = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    mail_server.tls.load_cert_chain(certificate)
    mail_server.tls_first = security == "SSL"
    settings = form(mail_server.server_address[1], security=security, username="wms", password="p@ss word")

    with pytest.raises(ValueError, match="certificate of 127.0.0.1 could not be checked"):
        ops.test_and_save(settings, "test")
    assert not mail_server.logins, "nothing is sent to a server that cannot prove who it is"

    trusting = ssl.create_default_context(cafile=str(certificate))
    monkeypatch.setattr(mail.ssl, "create_default_context", lambda: trusting)
    with pytest.raises(ValueError, match="refused the user name or password.*Nothing was saved"):
        ops.test_and_save({**settings, "password": "wrong"}, "test")
    assert ops.test_and_save(settings, "test") == {"to": "admin@example.com"}
    assert mail_server.logins[-1] == ["wms", "p@ss word"]
    assert len(mail_server.messages) == 1


def test_sign_in_details_are_never_used_without_encryption(as_admin):
    ops.save(form(25, username="wms", password="secret"), "test")
    assert mail.load_settings()["username"] is None and mail.load_settings()["password"] is None


def test_only_administrators_can_use_the_operations(app):
    with app.test_request_context():
        for operation in ops.OPERATIONS.values():
            with pytest.raises(ValueError, match="Only administrators"):
                operation(form(25), "test")


def test_api_description_needs_sign_in(app):
    client = app.test_client()
    for path in ("/api/openapi.json", "/api/openapi-engine.json"):
        response = client.get(path)
        assert response.status_code == 401 and "paths" not in response.json
    for path in ("/api/swagger", "/api/swagger-engine"):
        response = client.get(path)
        assert (response.status_code, response.location) == (302, "/ui")
    client.get("/test/login/admin")
    assert "paths" in client.get("/api/openapi.json").json
    assert "paths" in client.get("/api/openapi-engine.json").json
    assert client.get("/api/swagger").status_code == 200
