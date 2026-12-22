from __future__ import annotations

from pathlib import Path

from app.graph.edges import compute_error_hash, evaluate_circuit_breaker, route_after_sandbox
from app.graph.state import PRGraphState
from app.sandbox.log_trimmer import trim_and_archive_log


def _make_state(**overrides) -> PRGraphState:
    base = {
        "run_id": "run_1",
        "thread_id": "thr_1",
        "repo_path": "demo_repo",
        "pr_id": "PR-1",
        "test_exit_code": 1,
        "retry_count": 0,
        "max_retries": 3,
        "token_used": 1000,
        "token_budget": 5000,
        "error_hashes": [],
    }
    base.update(overrides)
    return PRGraphState(**base)


def test_route_after_sandbox_retries_when_safe():
    state = _make_state(test_exit_code=1, retry_count=1, error_hashes=["aaa", "bbb"])
    assert evaluate_circuit_breaker(state) is None
    assert route_after_sandbox(state) == "self_healing_fixer"


def test_route_after_sandbox_passes_to_hitl():
    state = _make_state(test_exit_code=0, retry_count=1)
    assert route_after_sandbox(state) == "hitl_gate"


def test_circuit_breaker_max_retries():
    state = _make_state(retry_count=3, max_retries=3)
    reason = evaluate_circuit_breaker(state)
    assert reason is not None and "Retry limit" in reason
    assert route_after_sandbox(state) == "hitl_gate"


def test_circuit_breaker_token_budget():
    state = _make_state(token_used=5000, token_budget=5000)
    reason = evaluate_circuit_breaker(state)
    assert reason is not None and "Token budget" in reason
    assert route_after_sandbox(state) == "hitl_gate"


def test_circuit_breaker_stagnant_error_hash():
    digest = compute_error_hash("[sandbox:abc123] AssertionError in 0.14s")
    digest_same = compute_error_hash("[sandbox:xyz999] AssertionError in 0.52s")
    assert digest == digest_same

    state = _make_state(retry_count=1, error_hashes=[digest, digest_same])
    reason = evaluate_circuit_breaker(state)
    assert reason is not None and "Stagnant repair" in reason
    assert route_after_sandbox(state) == "hitl_gate"


def test_log_trimmer_keeps_head_and_tail_and_archives_full_log(tmp_path: Path):
    head = "H" * 1000
    middle = "M" * 2500
    tail = "T" * 3000
    raw = head + middle + tail

    result = trim_and_archive_log(raw, archive_dir=tmp_path, exec_id="exec_trim_01")
    assert result.was_trimmed is True
    assert result.original_length == 6500
    assert result.trimmed_text.startswith(head)
    assert result.trimmed_text.endswith(tail)
    assert "TRUNCATED 2500 chars" in result.trimmed_text
    assert result.archive_path is not None
    assert Path(result.archive_path).read_text(encoding="utf-8") == raw
