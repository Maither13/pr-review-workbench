export type RunStatus =
  | "queued"
  | "running"
  | "awaiting_approval"
  | "completed"
  | "rejected"
  | "circuit_broken"
  | "cancelled"
  | "failed";

export type RiskLevel = "high" | "medium" | "low";
export type ApprovalDecision = "approve" | "reject" | "revise";
export type AgentNodeId =
  | "diff_planner"
  | "code_reviewer"
  | "sandbox_runner"
  | "self_healing_fixer"
  | "hitl_gate";

export type NodeRuntimeStatus = "idle" | "running" | "completed" | "failed" | "waiting";

export interface ChangedFile {
  path: string;
  risk: RiskLevel;
  additions: number;
  deletions: number;
  summary: string;
}

export interface ReviewIssue {
  file_path: string;
  line: number;
  severity: RiskLevel;
  title: string;
  suggestion: string;
}

export interface CreateRunRequest {
  repo_path: string;
  pr_id: string;
  diff_spec?: string;
  github_pr_url?: string;
  test_command?: string;
  token_budget: number;
  max_retries: number;
}

export interface RunSummary {
  run_id: string;
  thread_id: string;
  repo_path: string;
  pr_id: string;
  status: RunStatus;
  token_used: number;
  token_budget: number;
  retry_count: number;
  max_retries: number;
  created_at: string;
  updated_at: string;
}

export interface PendingApproval {
  approval_id: string;
  patch_diff: string;
  summary: string;
  issues_count: number;
  decision?: string | null;
  feedback?: string | null;
  circuit_breaker_reason?: string | null;
  created_at?: string;
  resolved_at?: string | null;
}

export interface SandboxExecutionRecord {
  exec_id: string;
  run_id: string;
  container_id: string;
  exit_code: number;
  log_summary: string;
  archive_path?: string | null;
  duration_ms: number;
  created_at: string;
}

export interface RunDetail extends RunSummary {
  diff_spec?: string;
  github_pr_url?: string;
  test_command?: string;
  diff_hash: string;
  cache_hit: boolean;
  ast_contexts: string[];
  changed_files: ChangedFile[];
  review_issues: ReviewIssue[];
  proposed_patch: string;
  patch_summary: string;
  patch_validation_error?: string | null;
  patch_applied?: boolean;
  applied_files?: string[];
  github_review_posted?: boolean;
  github_review_url?: string | null;
  final_report: string;
  circuit_breaker_reason?: string | null;
  pending_approval?: PendingApproval | null;
  sandbox_executions: SandboxExecutionRecord[];
}

export interface ApprovalRequest {
  approval_id: string;
  decision: ApprovalDecision;
  feedback: string;
  apply_patch?: boolean;
  post_github_review?: boolean;
}

export interface ApprovalResponse {
  thread_id: string;
  approval_id: string;
  decision: ApprovalDecision;
  status: string;
}

export interface CancelRunResponse {
  thread_id: string;
  status: RunStatus;
  message: string;
}

export interface DeleteRunResponse {
  thread_id: string;
  deleted: boolean;
  removed_logs: number;
}

export interface WorkspaceEntry {
  path: string;
  label: string;
  is_default: boolean;
  is_git: boolean;
  exists: boolean;
}

export interface WorkspaceListResponse {
  default_root: string;
  workspaces: WorkspaceEntry[];
}

export interface DemoResetResponse {
  repo_path: string;
  restored_files: string[];
  message: string;
}

export interface ReplayRunRequest {
  checkpoint_id: string;
  max_retries?: number;
  token_budget?: number;
  instruction_override?: string;
}

export interface ReplayRunResponse {
  source_thread_id: string;
  source_checkpoint_id: string;
  new_run_id: string;
  new_thread_id: string;
  status: RunStatus;
}

export interface RunDiffResponse {
  thread_id: string;
  pr_id: string;
  diff_hash: string;
  raw_diff: string;
  proposed_patch: string;
}

export interface RepoFileResponse {
  thread_id: string;
  path: string;
  content: string;
  truncated: boolean;
}

export interface ExecutionLogResponse {
  thread_id: string;
  exec_id: string;
  exit_code: number;
  container_id: string;
  duration_ms: number;
  full_log: string;
  from_archive: boolean;
}

export interface CheckpointItem {
  checkpoint_id: string;
  parent_id?: string | null;
  node: string;
  next_node?: string | null;
  created_at: string;
  state: Record<string, unknown>;
}

export interface CheckpointListResponse {
  thread_id: string;
  checkpoints: CheckpointItem[];
}

export interface HealthResponse {
  status: string;
  version?: string;
  llm_provider: string;
  llm_model?: string;
  sandbox_mode: string;
  sandbox_image?: string;
}

export type LLMProviderType = "mock" | "openai_compatible";

export interface LLMSettingsResponse {
  provider: LLMProviderType;
  base_url: string;
  model: string;
  has_api_key: boolean;
  api_key_masked: string;
  has_github_token?: boolean;
  github_token_masked?: string;
  secrets_encrypted?: boolean;
  source: "env" | "saved";
}

export interface LLMSettingsUpdateRequest {
  provider: LLMProviderType;
  base_url: string;
  model: string;
  api_key?: string;
  clear_api_key?: boolean;
  github_token?: string;
  clear_github_token?: boolean;
}

export interface LLMTestRequest {
  base_url: string;
  model: string;
  api_key?: string;
}

export interface LLMTestResponse {
  ok: boolean;
  latency_ms: number;
  model: string;
  message: string;
}

export type SandboxModeType = "mock" | "local" | "docker";
export type SandboxPresetId = "debian" | "alpine" | "ubuntu" | "custom";

export interface SandboxPresetInfo {
  id: "debian" | "alpine" | "ubuntu";
  label: string;
  base_image: string;
  image_tag: string;
  dockerfile: string;
  build_cmd: string;
  description: string;
  installed: boolean;
}

export interface SandboxSettingsResponse {
  mode: SandboxModeType;
  preset: SandboxPresetId;
  image: string;
  custom_image: string;
  auto_build_deps_image?: boolean;
  docker_available: boolean;
  docker_version?: string | null;
  docker_error?: string | null;
  presets: SandboxPresetInfo[];
  source: "env" | "saved";
}

export interface SandboxSettingsUpdateRequest {
  mode: SandboxModeType;
  preset: SandboxPresetId;
  custom_image?: string;
  auto_build_deps_image?: boolean;
}

export interface TimelineEvent {
  id: string;
  event: "node_state" | "hitl_interrupt" | "run_finished" | "system";
  node?: string;
  status?: string;
  summary: string;
  timestamp: string;
}

export interface TerminalLine {
  id: string;
  line: string;
  level: "info" | "error" | "warn";
  retry: number;
  timestamp: string;
}
