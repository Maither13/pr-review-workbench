import type {
  AgentNodeId,
  NodeRuntimeStatus,
  PendingApproval,
  RunStatus,
  RunSummary,
  TerminalLine,
} from "../../api/types";
import {
  MOCK_AST_CONTEXTS,
  MOCK_CHANGED_FILES,
  MOCK_DIFF_HASH,
  MOCK_FILES,
  MOCK_RAW_DIFF,
  MOCK_REVIEW_ISSUES,
  applyMockPatch,
  buildMockReplaySteps,
  buildMockReviseSteps,
  buildMockWorkflowSteps,
  type MockStreamStep,
} from "../../mocks/mockStream";
import {
  createRunView,
  initialNodeStates,
  nowTime,
  pushTimeline,
  uid,
  type MockSlice,
  type RunView,
  type SliceCreator,
} from "./types";

const mockTimers = new Map<string, number[]>();
const mockLogs = new Map<string, string>();
const mockFileOverrides = new Map<string, string>();

function clearTimersForThread(threadId: string) {
  const timers = mockTimers.get(threadId);
  if (timers) {
    for (const t of timers) window.clearTimeout(t);
    mockTimers.delete(threadId);
  }
}

function clearAllMockTimers() {
  for (const timers of mockTimers.values()) {
    for (const t of timers) window.clearTimeout(t);
  }
  mockTimers.clear();
}

const mockFileContent = (threadId: string, path: string): string | undefined =>
  mockFileOverrides.get(`${threadId}::${path}`) ?? MOCK_FILES[path];

export const createMockSlice: SliceCreator<MockSlice> = (set, get) => {
  const applyMockStep = (threadId: string, step: MockStreamStep) => {
    const ckpt = step.checkpoint ? { ...step.checkpoint, created_at: new Date().toISOString() } : null;

    if (step.event === "node_state") {
      const node = step.data.node as AgentNodeId;
      const status = step.data.status as NodeRuntimeStatus;
      const retry = Number(step.data.retry ?? 0);
      const summary = String(step.data.summary ?? "");
      const tokenUsed = step.data.token_used !== undefined ? Number(step.data.token_used) : undefined;
      if (step.execution) mockLogs.set(step.execution.exec_id, step.execution.log);

      get()._patchView(threadId, (v) => {
        const extra: Partial<RunView> = {};
        if (node === "diff_planner" && status === "completed") {
          extra.changedFiles = MOCK_CHANGED_FILES;
          extra.astContexts = MOCK_AST_CONTEXTS;
          extra.rawDiff = MOCK_RAW_DIFF;
          extra.diffHash = MOCK_DIFF_HASH;
        }
        if (node === "code_reviewer" && status === "completed") {
          extra.reviewIssues = MOCK_REVIEW_ISSUES;
        }
        if (node === "self_healing_fixer" && status === "completed" && step.patch) {
          extra.proposedPatch = step.patch;
          extra.patchSummary = summary;
        }
        if (step.execution) {
          const ex = step.execution;
          extra.executions = [
            ...v.executions,
            {
              exec_id: ex.exec_id,
              run_id: v.runId,
              container_id: ex.container_id,
              exit_code: ex.exit_code,
              log_summary: ex.log,
              archive_path: `mock://sandbox_logs/${ex.exec_id}.log`,
              duration_ms: ex.duration_ms,
              created_at: new Date().toISOString(),
            },
          ];
        }
        return {
          ...extra,
          status: status === "waiting" ? "awaiting_approval" : "running",
          retryCount: Math.max(v.retryCount, retry),
          tokenUsed: tokenUsed ?? v.tokenUsed,
          nodeStates: { ...v.nodeStates, [node]: { status, retry, summary } },
          timeline: pushTimeline(v, { event: "node_state", node, status, summary }),
          checkpoints: ckpt ? [...v.checkpoints, ckpt] : v.checkpoints,
        };
      });
      return;
    }

    if (step.event === "sandbox_log") {
      get()._patchView(threadId, (v) => ({
        terminalLines: [
          ...v.terminalLines,
          {
            id: uid("log"),
            line: String(step.data.line ?? ""),
            level: (step.data.level as TerminalLine["level"]) || "info",
            retry: v.nodeStates.sandbox_runner.retry,
            timestamp: nowTime(),
          },
        ],
      }));
      return;
    }

    const pending: PendingApproval = {
      approval_id: String(step.data.approval_id ?? ""),
      patch_diff: String(step.data.patch_diff ?? ""),
      summary: String(step.data.summary ?? ""),
      issues_count: Number(step.data.issues_count ?? 0),
      created_at: new Date().toISOString(),
    };
    get()._patchView(threadId, (v) => ({
      status: "awaiting_approval",
      pendingApproval: pending,
      proposedPatch: pending.patch_diff || v.proposedPatch,
      timeline: pushTimeline(v, {
        event: "hitl_interrupt",
        node: "hitl_gate",
        status: "waiting",
        summary: `等待你审批（${pending.approval_id}）`,
      }),
      checkpoints: ckpt ? [...v.checkpoints, ckpt] : v.checkpoints,
    }));
    if (get().activeThreadId === threadId && get().seenApprovalId !== pending.approval_id) {
      get().openDrawer("approval");
      set({ seenApprovalId: pending.approval_id });
    }
  };

  const runMockSteps = (threadId: string, steps: MockStreamStep[]) => {
    let elapsed = 0;
    const timers = mockTimers.get(threadId) ?? [];
    for (const step of steps) {
      elapsed += step.delayMs;
      timers.push(window.setTimeout(() => applyMockStep(threadId, step), elapsed));
    }
    mockTimers.set(threadId, timers);
  };

  return {
    _clearMockState: () => {
      clearAllMockTimers();
    },

    _startMockRun: (repoPath, prId, options) => {
      const threadId = uid("thr");
      const runId = uid("run");
      const now = new Date().toISOString();
      const summary: RunSummary = {
        run_id: runId,
        thread_id: threadId,
        repo_path: repoPath,
        pr_id: prId,
        status: "running",
        token_used: 0,
        token_budget: options.tokenBudget,
        retry_count: 0,
        max_retries: options.maxRetries,
        created_at: now,
        updated_at: now,
      };
      const view = createRunView({
        threadId,
        runId,
        repoPath,
        prId,
        diffSpec: options.diffSpec ?? "",
        githubPrUrl: options.githubPrUrl ?? "",
        testCommand: options.testCommand ?? "",
        status: "running",
        tokenBudget: options.tokenBudget,
        maxRetries: options.maxRetries,
      });
      set((s) => ({
        runs: [summary, ...s.runs],
        views: { ...s.views, [threadId]: view },
        activeThreadId: threadId,
        bottomTab: "patch",
        newRunOpen: false,
        drawerOpen: false,
        drawerTab: "timeline",
        selectedFile: null,
        filePreview: null,
        focusLine: null,
      }));
      runMockSteps(threadId, buildMockWorkflowSteps(threadId));
    },

    _cancelMockRun: (threadId) => {
      clearTimersForThread(threadId);
      get()._patchView(threadId, (v) => ({
        status: "cancelled",
        pendingApproval: null,
        finalReport: "任务已被用户手动中止",
        timeline: pushTimeline(v, {
          event: "run_finished",
          status: "cancelled",
          summary: "任务已被用户手动中止",
        }),
      }));
      set({ notice: "已取消演示任务" });
    },

    _deleteMockRun: (threadId) => {
      clearTimersForThread(threadId);
      set((s) => {
        const runs = s.runs.filter((r) => r.thread_id !== threadId);
        const nextViews = { ...s.views };
        delete nextViews[threadId];
        const nextActive =
          s.activeThreadId === threadId ? (runs[0]?.thread_id ?? null) : s.activeThreadId;
        return {
          runs,
          views: nextViews,
          activeThreadId: nextActive,
          selectedFile: s.activeThreadId === threadId ? null : s.selectedFile,
          filePreview: s.activeThreadId === threadId ? null : s.filePreview,
          notice: "已删除任务记录",
        };
      });
    },

    _submitMockApproval: (threadId, decision, feedback, applyPatch) => {
      const view = get().views[threadId];
      if (!view) {
        set({ isSubmittingApproval: false });
        return;
      }

      if (decision === "revise") {
        const reviseRound = view.reviseCount + 1;
        const lastCkpt = view.checkpoints[view.checkpoints.length - 1]?.checkpoint_id ?? null;
        const reviseSummary = `已打回重修（第 ${reviseRound} 次）`;
        get()._patchView(threadId, (v) => ({
          pendingApproval: null,
          status: "running",
          reviseCount: reviseRound,
          maxRetries: Math.max(v.maxRetries, v.retryCount + 1),
          nodeStates: {
            ...v.nodeStates,
            hitl_gate: { status: "completed", retry: v.retryCount, summary: reviseSummary },
          },
          timeline: pushTimeline(v, {
            event: "node_state",
            node: "hitl_gate",
            status: "completed",
            summary: `${reviseSummary}：${feedback}`,
          }),
        }));
        runMockSteps(
          threadId,
          buildMockReviseSteps(threadId, {
            retry: view.retryCount,
            reviseRound,
            feedback,
            parentCheckpointId: lastCkpt,
            tokenBase: view.tokenUsed,
          })
        );
        set({
          isSubmittingApproval: false,
          drawerOpen: false,
          notice: "已打回，正在按你的备注重新改补丁",
        });
        return;
      }

      const isApprove = decision === "approve";
      const willApply = isApprove && applyPatch && view.proposedPatch.trim().length > 0;
      if (willApply) {
        const original = mockFileContent(threadId, "auth.py") ?? "";
        mockFileOverrides.set(`${threadId}::auth.py`, applyMockPatch(original, view.proposedPatch));
      }
      const finalStatus: RunStatus = isApprove
        ? "completed"
        : view.circuitBreakerReason
          ? "circuit_broken"
          : "rejected";
      const finalReport = isApprove
        ? `已批准补丁。共修复 ${view.retryCount} 轮，用了 ${view.tokenUsed.toLocaleString()} Token。` +
          (willApply ? " 已写入 auth.py。" : "") +
          (feedback ? ` 备注：${feedback}` : "")
        : `已驳回补丁。` + (feedback ? ` 理由：${feedback}` : "");

      get()._patchView(threadId, (v) => ({
        status: finalStatus,
        finalReport,
        pendingApproval: null,
        patchApplied: willApply,
        appliedFiles: willApply ? ["auth.py"] : [],
        nodeStates: {
          ...v.nodeStates,
          hitl_gate: {
            status: "completed",
            retry: v.retryCount,
            summary: isApprove ? (willApply ? "已批准，补丁已写入" : "已批准") : "已驳回",
          },
        },
        timeline: pushTimeline(v, {
          event: "run_finished",
          node: "hitl_gate",
          status: finalStatus,
          summary: finalReport,
        }),
      }));
      set({
        isSubmittingApproval: false,
        drawerOpen: false,
        notice: isApprove ? "审批通过，任务已完成" : "已驳回该补丁",
      });
      if (willApply && get().selectedFile === "auth.py") void get().selectFile("auth.py");
    },

    _replayMock: (sourceThreadId, checkpointId, instruction, maxRetries) => {
      const source = get().views[sourceThreadId];
      const ckpt = source?.checkpoints.find((c) => c.checkpoint_id === checkpointId);
      if (!source || !ckpt) {
        set({ isReplaying: false, errorMessage: `未找到快照 ${checkpointId}` });
        return;
      }

      const threadId = uid("thr");
      const runId = uid("run");
      const now = new Date().toISOString();
      const tokenBase = Number(ckpt.state.token_used ?? 0) || 0;
      const reuseSummary = `复用快照 ${checkpointId}`;
      const nodeStates = initialNodeStates();
      nodeStates.diff_planner = { status: "completed", retry: 0, summary: reuseSummary };
      nodeStates.code_reviewer = { status: "completed", retry: 0, summary: reuseSummary };
      const prId = `${source.prId}@replay`;

      const view = createRunView({
        threadId,
        runId,
        repoPath: source.repoPath,
        prId,
        status: "running",
        tokenUsed: tokenBase,
        tokenBudget: source.tokenBudget,
        maxRetries,
        diffHash: source.diffHash,
        cacheHit: source.cacheHit,
        astContexts: source.astContexts,
        changedFiles: source.changedFiles,
        reviewIssues: source.reviewIssues,
        rawDiff: source.rawDiff,
        nodeStates,
        timeline: [
          {
            id: uid("evt"),
            event: "system",
            summary:
              `从 ${source.threadId} 的快照 ${checkpointId} 重跑` +
              (instruction ? `，要求：${instruction}` : ""),
            timestamp: nowTime(),
          },
        ],
      });
      const summary: RunSummary = {
        run_id: runId,
        thread_id: threadId,
        repo_path: source.repoPath,
        pr_id: prId,
        status: "running",
        token_used: tokenBase,
        token_budget: source.tokenBudget,
        retry_count: 0,
        max_retries: maxRetries,
        created_at: now,
        updated_at: now,
      };
      set((s) => ({
        runs: [summary, ...s.runs],
        views: { ...s.views, [threadId]: view },
        activeThreadId: threadId,
        bottomTab: "patch",
        newRunOpen: false,
        drawerOpen: false,
        drawerTab: "timeline",
        selectedFile: null,
        filePreview: null,
        focusLine: null,
        isReplaying: false,
        notice: `已从 ${checkpointId} 分支出新任务 ${threadId}`,
      }));
      runMockSteps(
        threadId,
        buildMockReplaySteps(threadId, { instruction, sourceCheckpointId: checkpointId, tokenBase })
      );
    },

    _selectMockFile: (threadId, path) => {
      const content = mockFileContent(threadId, path);
      set({
        filePreview: {
          path,
          content: content ?? `# ${path} 不在 Mock 演示仓库中`,
          truncated: false,
        },
        filePreviewLoading: false,
      });
    },

    _openMockFullLog: (threadId, execId) => {
      const view = get().views[threadId];
      const record = view?.executions.find((e) => e.exec_id === execId);
      const log = mockLogs.get(execId);
      set({
        logModal: {
          open: true,
          loading: false,
          execId,
          data:
            record && log
              ? {
                  thread_id: threadId,
                  exec_id: execId,
                  exit_code: record.exit_code,
                  container_id: record.container_id,
                  duration_ms: record.duration_ms,
                  full_log: log,
                  from_archive: true,
                }
              : null,
          error: record && log ? null : "未找到该次执行的归档日志",
        },
      });
    },
  };
};
