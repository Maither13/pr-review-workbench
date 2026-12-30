from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field

RunStatus = Literal[
    "queued",
    "running",
    "awaiting_approval",
    "completed",
    "rejected",
    "circuit_broken",
    "cancelled",
    "failed",
]

RiskLevel = Literal["high", "medium", "low"]
ApprovalDecision = Literal["approve", "reject", "revise"]
SSEEventType = Literal["node_state", "sandbox_log", "hitl_interrupt", "run_finished"]


class ChangedFile(BaseModel):
    path: str
    risk: RiskLevel = "low"
    additions: int = 0
    deletions: int = 0
    summary: str = ""


class ReviewIssue(BaseModel):
    file_path: str
    line: int = Field(ge=1)
    severity: RiskLevel
    title: str
    suggestion: str


class CreateRunRequest(BaseModel):
    repo_path: str = Field(default="evals/demo_repo", min_length=1)
    pr_id: str = Field(default="PR-42", min_length=1)
    diff_spec: str = Field(default="", max_length=200)
    github_pr_url: str = Field(default="", max_length=400)
    test_command: str = Field(default="", max_length=300)
    token_budget: int = Field(default=12000, ge=500, le=500000)
    max_retries: int = Field(default=3, ge=0, le=10)


class RunSummary(BaseModel):
    run_id: str
    thread_id: str
    repo_path: str
    pr_id: str
    status: RunStatus
    token_used: int = 0
    token_budget: int
    retry_count: int = 0
    max_retries: int = 3
    created_at: str
    updated_at: str


class PendingApproval(BaseModel):
    approval_id: str
    patch_diff: str
    summary: str
    issues_count: int = 0
    decision: str | None = None
    feedback: str | None = None
    created_at: str
    resolved_at: str | None = None


class SandboxExecutionRecord(BaseModel):
    exec_id: str
    run_id: str
    container_id: str
    exit_code: int
    log_summary: str
    archive_path: str | None = None
    duration_ms: int
    created_at: str


class RunDetail(RunSummary):
    diff_spec: str = ""
    github_pr_url: str = ""
    test_command: str = ""
    diff_hash: str = ""
    cache_hit: bool = False
    ast_contexts: list[str] = Field(default_factory=list)
    changed_files: list[ChangedFile] = Field(default_factory=list)
    review_issues: list[ReviewIssue] = Field(default_factory=list)
    proposed_patch: str = ""
    patch_summary: str = ""
    patch_validation_error: str | None = None
    patch_applied: bool = False
    applied_files: list[str] = Field(default_factory=list)
    github_review_posted: bool = False
    github_review_url: str | None = None
    final_report: str = ""
    circuit_breaker_reason: str | None = None
    pending_approval: PendingApproval | None = None
    sandbox_executions: list[SandboxExecutionRecord] = Field(default_factory=list)


class ApprovalRequest(BaseModel):
    approval_id: str = Field(min_length=1)
    decision: ApprovalDecision
    feedback: str = ""
    apply_patch: bool | None = None
    post_github_review: bool = False


class CancelRunResponse(BaseModel):
    thread_id: str
    status: RunStatus
    message: str


class DeleteRunResponse(BaseModel):
    thread_id: str
    deleted: bool
    removed_logs: int = 0


class WorkspaceEntry(BaseModel):
    path: str
    label: str
    is_default: bool = False
    is_git: bool = False
    exists: bool = True


class WorkspaceListResponse(BaseModel):
    default_root: str
    workspaces: list[WorkspaceEntry] = Field(default_factory=list)


class WorkspacePathRequest(BaseModel):
    path: str = Field(min_length=1, max_length=500)


class DemoResetResponse(BaseModel):
    repo_path: str
    restored_files: list[str] = Field(default_factory=list)
    message: str


class ApprovalResponse(BaseModel):
    thread_id: str
    approval_id: str
    decision: ApprovalDecision
    status: str


class ReplayRunRequest(BaseModel):
    checkpoint_id: str = Field(min_length=1)
    max_retries: int | None = Field(default=None, ge=0, le=10)
    token_budget: int | None = Field(default=None, ge=500, le=500000)
    instruction_override: str = ""


class ReplayRunResponse(BaseModel):
    source_thread_id: str
    source_checkpoint_id: str
    new_run_id: str
    new_thread_id: str
    status: RunStatus


class CheckpointItem(BaseModel):
    checkpoint_id: str
    parent_id: str | None = None
    node: str
    next_node: str | None = None
    created_at: str
    state: dict[str, Any] = Field(default_factory=dict)


class CheckpointListResponse(BaseModel):
    thread_id: str
    checkpoints: list[CheckpointItem]


class RunDiffResponse(BaseModel):
    thread_id: str
    pr_id: str
    diff_hash: str
    raw_diff: str
    proposed_patch: str


class RepoFileResponse(BaseModel):
    thread_id: str
    path: str
    content: str
    truncated: bool = False


class ExecutionLogResponse(BaseModel):
    thread_id: str
    exec_id: str
    exit_code: int
    container_id: str
    duration_ms: int
    full_log: str
    from_archive: bool


class SSEEventEnvelope(BaseModel):
    event: SSEEventType
    data: dict[str, Any]
    timestamp: str


LLMProviderType = Literal["mock", "openai_compatible"]


class LLMSettingsResponse(BaseModel):
    provider: LLMProviderType
    base_url: str
    model: str
    has_api_key: bool
    api_key_masked: str = ""
    has_github_token: bool = False
    github_token_masked: str = ""
    secrets_encrypted: bool = False
    source: Literal["env", "saved"] = "env"


class LLMSettingsUpdateRequest(BaseModel):
    provider: LLMProviderType
    base_url: str = Field(default="https://api.deepseek.com/v1", min_length=1, max_length=300)
    model: str = Field(default="deepseek-chat", min_length=1, max_length=120)
    api_key: str | None = Field(default=None, max_length=400)
    clear_api_key: bool = False
    github_token: str | None = Field(default=None, max_length=400)
    clear_github_token: bool = False


class LLMTestRequest(BaseModel):
    base_url: str = Field(default="https://api.deepseek.com/v1", min_length=1, max_length=300)
    model: str = Field(default="deepseek-chat", min_length=1, max_length=120)
    api_key: str | None = Field(default=None, max_length=400)


class LLMTestResponse(BaseModel):
    ok: bool
    latency_ms: int
    model: str
    message: str


SandboxModeType = Literal["mock", "local", "docker"]
SandboxPresetId = Literal["debian", "alpine", "ubuntu", "custom"]


class SandboxPresetInfo(BaseModel):
    id: Literal["debian", "alpine", "ubuntu"]
    label: str
    base_image: str
    image_tag: str
    dockerfile: str
    build_cmd: str
    description: str
    installed: bool = False


class SandboxSettingsResponse(BaseModel):
    mode: SandboxModeType
    preset: SandboxPresetId
    image: str
    custom_image: str = ""
    auto_build_deps_image: bool = False
    docker_available: bool = False
    docker_version: str | None = None
    docker_error: str | None = None
    presets: list[SandboxPresetInfo] = Field(default_factory=list)
    source: Literal["env", "saved"] = "env"


class SandboxSettingsUpdateRequest(BaseModel):
    mode: SandboxModeType
    preset: SandboxPresetId = "debian"
    custom_image: str = Field(default="", max_length=200)
    auto_build_deps_image: bool = False
