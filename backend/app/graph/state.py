from __future__ import annotations

from typing import Any

from pydantic import BaseModel, Field

from app.api.schemas import ChangedFile, ReviewIssue


class PRGraphState(BaseModel):
    """Strictly typed graph state shared across nodes (never carries raw chat history)."""

    run_id: str
    thread_id: str
    repo_path: str
    pr_id: str
    diff_spec: str = ""
    github_pr_url: str = ""
    test_command: str = ""

    diff_hash: str = ""
    raw_diff: str = ""
    cache_hit: bool = False
    ast_contexts: list[str] = Field(default_factory=list)
    changed_files: list[ChangedFile] = Field(default_factory=list)
    diff_chunks: list[str] = Field(default_factory=list)
    review_issues: list[ReviewIssue] = Field(default_factory=list)

    test_exit_code: int | None = None
    trimmed_logs: str = ""
    error_hashes: list[str] = Field(default_factory=list)

    retry_count: int = 0
    max_retries: int = 3
    proposed_patch: str = ""
    patch_summary: str = ""
    patch_validation_error: str | None = None
    instruction_override: str = ""
    repair_history: list[dict[str, Any]] = Field(default_factory=list)
    tool_observations: list[str] = Field(default_factory=list)

    token_used: int = 0
    token_budget: int = 12000
    circuit_breaker_reason: str | None = None

    approval_id: str | None = None
    approval_decision: str | None = None
    approval_feedback: str = ""
    revise_count: int = 0
    patch_applied: bool = False
    applied_files: list[str] = Field(default_factory=list)
    github_review_posted: bool = False
    github_review_url: str | None = None

    final_status: str | None = None
    final_report: str = ""
