from log_redactor import redact_secrets


def test_preserves_trailing_text_and_multiple_keys():
    line = "req user=alice api_key=sk-12345 status=200 token=tok_abc99 latency=12ms"
    out = redact_secrets(line)
    assert out == "req user=alice api_key=[REDACTED] status=200 token=[REDACTED] latency=12ms"


def test_redacts_bearer_header_case_insensitively():
    line = "headers={authorization: Bearer eyJhbGciOiJIUzI1NiJ9.abc.def} path=/health"
    out = redact_secrets(line)
    assert "eyJhbGciOiJIUzI1NiJ9" not in out
    assert "Bearer [REDACTED]" in out
    assert "path=/health" in out
