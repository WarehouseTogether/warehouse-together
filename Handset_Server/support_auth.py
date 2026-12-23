"""Short-lived, purpose-bound messages between the web and handset services."""
from itsdangerous import URLSafeTimedSerializer, BadData


def bearer_is_ended(value):
    return isinstance(value, str) and value.startswith('revoked:')


def sign(secret, purpose, payload):
    if not secret:
        raise ValueError("Handset support requires SECRET_KEY")
    return URLSafeTimedSerializer(secret, salt="handset-support-v1").dumps({"purpose": purpose, "payload": payload})


def verify(secret, purpose, token):
    if not secret:
        raise BadData("Missing support signing key")
    envelope = URLSafeTimedSerializer(secret, salt="handset-support-v1").loads(token, max_age=60)
    if not isinstance(envelope, dict) or envelope.get("purpose") != purpose or not isinstance(envelope.get("payload"), dict):
        raise BadData("Invalid support message")
    return envelope["payload"]
