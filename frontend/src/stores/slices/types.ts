import type { StateCreator } from "zustand";
import type {
  AgentNodeId,
  ApprovalDecision,
  ChangedFile,
  CheckpointItem,
  ExecutionLogResponse,
  NodeRuntimeStatus,
  PendingApproval,
  ReviewIssue,
  RunStatus,
  RunSummary,
  SandboxExecutionRecord,
  TerminalLine,
  TimelineEvent,
  WorkspaceEntry,
} from "../../api/types";

export type WorkbenchMode = "live" | "mock";
export type BottomTab = "patch" | "raw" | "source" | "terminal" | "executions";
export type DrawerTab = "approval" | "timeline" | "checkpoints";

export interface NodeViewState {
  status: NodeRuntimeStatus;
  retry: number;
  summary: string;
}

export interface RunView {
  threadId: string;
  runId: string;
  repoPath: string;
  prId: string;
  diffSpec: string;
  githubPrUrl: string;
  testCommand: string;
  status: RunStatus;
  tokenUsed: number;
  tokenBudget: number;
  retryCount: number;
  maxRetries: number;
  diffHash: string;
  cacheHit: boolean;
  astContexts: string[];
  changedFiles: ChangedFile[];
  reviewIssues: ReviewIssue[];
  proposedPatch: string;
  patchSummary: string;
  patchValidationError: string | null;
  patchApplied: boolean;
  appliedFiles: string[];
  githubReviewPosted: boolean;
  githubReviewUrl: string | null;
  circuitBreakerReason: string | null;
  finalReport: string;
  rawDiff: string;
  nodeStates: Record<AgentNodeId, NodeViewState>;
  terminalLines: TerminalLine[];
  timeline: TimelineEvent[];
  checkpoints: CheckpointItem[];
  executions: SandboxExecutionRecord[];
  pendingApproval: PendingApproval | null;
  reviseCount: number;
}

export interface FilePreview {
  path: string;
  content: string;
  truncated: boolean;
}

export interface LogModalState {
  open: boolean;
  loading: boolean;
  execId: string | null;
  data: ExecutionLogResponse | null;
  error: string | null;
}

export interface RunOptions {
  tokenBudget: number;
  maxRetries: number;
  diffSpec?: string;
  githubPrUrl?: string;
  testCommand?: string;
}

export const TERMINAL_STATUSES: ReadonlySet<RunStatus> = new Set([
  "completed",
  "rejected",
  "circuit_broken",
  "cancelled",
  "failed",
]);

export const isTerminalStatus = (status: RunStatus) => TERMINAL_STATUSES.has(status);

export const initialNodeStates = (): Record<AgentNodeId, NodeViewState> => ({
  diff_planner: { status: "idle", retry: 0, summary: "读取 PR 变更" },
  code_reviewer: { status: "idle", retry: 0, summary: "审查改动" },
  sandbox_runner: { status: "idle", retry: 0, summary: "在隔离容器里跑测试" },
  self_healing_fixer: { status: "idle", retry: 0, summary: "测试失败时写补丁" },
  hitl_gate: { status: "idle", retry: 0, summary: "合入前由你审批" },
});

export function createRunView(seed: Partial<RunView> & Pick<RunView, "threadId">): RunView {
  return {
    runId: "",
    repoPath: "",
    prId: "",
    diffSpec: "",
    githubPrUrl: "",
    testCommand: "",
    status: "queued",
    tokenUsed: 0,
    tokenBudget: 12000,
    retryCount: 0,
    maxRetries: 3,
    diffHash: "",
    cacheHit: false,
    astContexts: [],
    changedFiles: [],
    reviewIssues: [],
    proposedPatch: "",
    patchSummary: "",
    patchValidationError: null,
    patchApplied: false,
    appliedFiles: [],
    githubReviewPosted: false,
    githubReviewUrl: null,
    circuitBreakerReason: null,
    finalReport: "",
    rawDiff: "",
    nodeStates: initialNodeStates(),
    terminalLines: [],
    timeline: [],
    checkpoints: [],
    executions: [],
    pendingApproval: null,
    reviseCount: 0,
    ...seed,
  };
}

export const EMPTY_VIEW: RunView = createRunView({ threadId: "" });

export const CLOSED_LOG_MODAL: LogModalState = {
  open: false,
  loading: false,
  execId: null,
  data: null,
  error: null,
};

export const nowTime = () => new Date().toLocaleTimeString("zh-CN", { hour12: false });
export const uid = (prefix: string) => `${prefix}_${Math.random().toString(36).slice(2, 10)}`;
export const errText = (err: unknown, fallback: string) => (err instanceof Error ? err.message : fallback);

export const pushTimeline = (v: RunView, evt: Omit<TimelineEvent, "id" | "timestamp">): TimelineEvent[] => {
  const last = v.timeline[v.timeline.length - 1];
  if (evt.event === "hitl_interrupt" && last?.node === "hitl_gate" && last.status === "waiting") {
    return v.timeline;
  }
  return [...v.timeline, { ...evt, id: uid("evt"), timestamp: nowTime() }];
};

export interface UiSlice {
  bottomTab: BottomTab;
  sidebarOpen: boolean;
  drawerOpen: boolean;
  drawerTab: DrawerTab;
  newRunOpen: boolean;
  settingsOpen: boolean;
  seenApprovalId: string | null;
  selectedFile: string | null;
  focusLine: number | null;
  filePreview: FilePreview | null;
  filePreviewLoading: boolean;
  rawDiffLoading: boolean;
  logModal: LogModalState;
  runSearch: string;
  runStatusFilter: string;
  isStarting: boolean;
  isSubmittingApproval: boolean;
  isReplaying: boolean;
  errorMessage: string | null;
  notice: string | null;

  setBottomTab: (tab: BottomTab) => void;
  toggleSidebar: () => void;
  setSidebarOpen: (open: boolean) => void;
  openDrawer: (tab?: DrawerTab) => void;
  closeDrawer: () => void;
  toggleDrawer: (tab?: DrawerTab) => void;
  setDrawerTab: (tab: DrawerTab) => void;
  setNewRunOpen: (open: boolean) => void;
  setSettingsOpen: (open: boolean) => void;
  setRunFilter: (search: string, status: string) => void;
  closeLogModal: () => void;
  dismissError: () => void;
  dismissNotice: () => void;
}

export interface LiveSlice {
  mode: WorkbenchMode;
  backendHealthy: boolean | null;
  backendInfo: string | null;
  runs: RunSummary[];
  views: Record<string, RunView>;
  activeThreadId: string | null;
  workspaces: WorkspaceEntry[];
  defaultWorkspaceRoot: string;

  setMode: (mode: WorkbenchMode) => void;
  checkBackendAndInit: (opts?: { silentFallback?: boolean }) => Promise<boolean>;
  refreshHealth: () => Promise<void>;
  refreshRuns: (silent?: boolean) => Promise<void>;
  refreshWorkspaces: () => Promise<void>;
  addWorkspace: (path: string) => Promise<boolean>;
  removeWorkspace: (path: string) => Promise<void>;
  resetDemoRepo: () => Promise<void>;
  selectRun: (threadId: string) => Promise<void>;
  startRun: (repoPath: string, prId: string, options: RunOptions) => Promise<void>;
  cancelRun: (threadId: string) => Promise<void>;
  deleteRun: (threadId: string) => Promise<void>;
  submitApproval: (
    decision: ApprovalDecision,
    feedback: string,
    applyPatch: boolean,
    postGithubReview?: boolean
  ) => Promise<void>;
  replayFromCheckpoint: (checkpointId: string, instruction: string, maxRetries: number) => Promise<void>;
  selectFile: (path: string, line?: number) => Promise<void>;
  loadRawDiff: () => Promise<void>;
  openFullLog: (execId: string) => Promise<void>;
}

export interface MockSlice {
  _startMockRun: (repoPath: string, prId: string, options: RunOptions) => void;
  _cancelMockRun: (threadId: string) => void;
  _deleteMockRun: (threadId: string) => void;
  _submitMockApproval: (
    threadId: string,
    decision: ApprovalDecision,
    feedback: string,
    applyPatch: boolean
  ) => void;
  _replayMock: (threadId: string, checkpointId: string, instruction: string, maxRetries: number) => void;
  _selectMockFile: (threadId: string, path: string) => void;
  _openMockFullLog: (threadId: string, execId: string) => void;
  _clearMockState: () => void;
}

export type WorkbenchStore = UiSlice & LiveSlice & MockSlice & {
  _patchView: (threadId: string, updater: Partial<RunView> | ((v: RunView) => Partial<RunView>)) => void;
};

export type SliceCreator<T> = StateCreator<WorkbenchStore, [], [], T>;
