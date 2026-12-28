import hashlib
import hmac
from webhook_auth import verify_webhook


def _sign(secret: str, ts: int, body: bytes) -> str:
    msg = f"{ts}.".encode("utf-8") + body
    return "sha256=" + hmac.new(secret.encode("utf-8"), msg, hashlib.sha256).hexdigest()


def test_valid_signature_and_case_insensitive_hex():
    sig = _sign("s3cr3t", 1000, b'{"ok":true}')
    assert verify_webhook("s3cr3t", 1000, b'{"ok":true}', sig, now=1050) is True
    assert verify_webhook("s3cr3t", 1000, b'{"ok":true}', sig.upper().replace("SHA256=", "sha256="), now=1050) is True


def test_rejects_future_replay_and_missing_prefix():
    sig = _sign("s3cr3t", 2000, b"{}")
    assert verify_webhook("s3cr3t", 2000, b"{}", sig, now=1000, tolerance_seconds=300) is False
    raw_hex = sig.removeprefix("sha256=")
    assert verify_webhook("s3cr3t", 1000, b"{}", raw_hex, now=1000) is False
