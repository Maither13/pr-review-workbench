import { apiClient, initApiBase } from "../../api/client";
import { subscribeRunStream } from "../../api/sse";
import type {
  AgentNodeId,
  NodeRuntimeStatus,
  PendingApproval,
  RunStatus,
  SandboxExecutionRecord,
  TerminalLine,
} from "../../api/types";
import { STATUS_LABEL } from "../../components/common/status";
import {
  CLOSED_LOG_MODAL,
  createRunView,
  errText,
  initialNodeStates,
  isTerminalStatus,
  nowTime,
  pushTimeline,
  uid,
  type LiveSlice,
  type NodeViewState,
  type SliceCreator,
} from "./types";

let unsubscribeStream: (() => void) | null = null;
const syncTimers = new Map<string, number>();
const followupTimers = new Set<number>();

function clearStream() {
  if (unsubscribeStream) {
    unsubscribeStream();
    unsubscribeStream = null;
  }
}

function clearAllSyncTimers() {
  for (const timer of syncTimers.values()) window.clearTimeout(timer);
  syncTimers.clear();
  for (const timer of followupTimers) window.clearTimeout(timer);
  followupTimers.clear();
}

function inferNodeStates(
  status: RunStatus,
  retryCount: number,
  hasFiles: boolean,
  hasIssues: boolean,
  executions: SandboxExecutionRecord[],
  hasPatch: boolean
): Record<AgentNodeId, NodeViewState> {
  const ns = initialNodeStates();
  const lastExec = executions[executions.length - 1];
  if (status === "completed") {
    ns.diff_planner = { status: "completed", retry: 0, summary: "" };
    ns.code_reviewer = { status: "completed", retry: 0, summary: "" };
    ns.sandbox_runner = { status: "completed", retry: retryCount, summary: "" };
    if (retryCount > 0 || hasPatch) {
      ns.self_healing_fixer = { status: "completed", retry: retryCount, summary: "" };
    }
    ns.hitl_gate = { status: "completed", retry: retryCount, summary: "" };
    return ns;
  }
  if (status === "awaiting_approval") {
    ns.diff_planner = { status: "completed", retry: 0, summary: "" };
    ns.code_reviewer = { status: "completed", retry: 0, summary: "" };
    ns.sandbox_runner = {
      status: lastExec && lastExec.exit_code !== 0 ? "failed" : "completed",
      retry: retryCount,
      summary: "",
    };
    if (retryCount > 0 || hasPatch) {
      ns.self_healing_fixer = { status: "completed", retry: retryCount, summary: "" };
    }
    ns.hitl_gate = { status: "waiting", retry: retryCount, summary: "" };
    return ns;
  }
  if (status === "rejected" || status === "circuit_broken" || status === "failed" || status === "cancelled") {
    if (hasFiles) ns.diff_planner = { status: "completed", retry: 0, summary: "" };
    if (hasIssues || executions.length > 0) ns.code_reviewer = { status: "completed", retry: 0, summary: "" };
    if (executions.length > 0) {
      ns.sandbox_runner = {
        status: lastExec && lastExec.exit_code === 0 ? "completed" : "failed",
        retry: retryCount,
        summary: "",
      };
    }
    if (retryCount > 0 || hasPatch) {
      ns.self_healing_fixer = {
        status: status === "circuit_broken" ? "failed" : "completed",
        retry: retryCount,
        summary: "",
      };
    }
    if (status === "rejected") ns.hitl_gate = { status: "failed", retry: retryCount, summary: "" };
  }
  return ns;
}

export const createLiveSlice: SliceCreator<LiveSlice> = (set, get) => {
  const loadRawDiffFor = async (threadId: string) => {
    try {
      const res = await apiClient.getRunDiff(threadId);
      get()._patchView(threadId, (v) => ({
        rawDiff: res.raw_diff,
        proposedPatch: res.proposed_patch || v.proposedPatch,
        diffHash: res.diff_hash || v.diffHash,
      }));
    } catch {
      // Raw diff is best-effort.
    }
  };

  const syncDetail = async (threadId: string) => {
    try {
      const [detail, ckpt] = await Promise.all([
        apiClient.getRunDetail(threadId),
        apiClient.getCheckpoints(threadId),
      ]);
      const pa = detail.pending_approval;
      const openApproval = pa && !pa.resolved_at ? pa : null;
      const status: RunStatus =
        openApproval && detail.status === "running" ? "awaiting_approval" : detail.status;

      get()._patchView(threadId, (v) => {
        const allIdle = Object.values(v.nodeStates).every((n) => n.status === "idle");
        const nextNodeStates =
          allIdle && status !== "queued" && status !== "running"
            ? inferNodeStates(
                status,
                detail.retry_count,
                (detail.changed_files ?? []).length > 0,
                (detail.review_issues ?? []).length > 0,
                detail.sandbox_executions ?? [],
                Boolean(detail.proposed_patch)
              )
            : v.nodeStates;
        return {
          runId: detail.run_id,
          repoPath: detail.repo_path,
          prId: detail.pr_id,
          diffSpec: detail.diff_spec ?? "",
          githubPrUrl: detail.github_pr_url ?? "",
          testCommand: detail.test_command ?? "",
          status,
          tokenUsed: detail.token_used,
          tokenBudget: detail.token_budget,
          retryCount: detail.retry_count,
          maxRetries: detail.max_retries,
          diffHash: detail.diff_hash ?? "",
          cacheHit: Boolean(detail.cache_hit),
          astContexts: detail.ast_contexts ?? [],
          changedFiles: detail.changed_files ?? [],
          reviewIssues: detail.review_issues ?? [],
          proposedPatch: detail.proposed_patch ?? "",
          patchSummary: detail.patch_summary ?? "",
          patchValidationError: detail.patch_validation_error ?? null,
          patchApplied: Boolean(detail.patch_applied),
          appliedFiles: detail.applied_files ?? [],
          githubReviewPosted: Boolean(detail.github_review_posted),
          githubReviewUrl: detail.github_review_url ?? null,
          circuitBreakerReason: detail.circuit_breaker_reason ?? null,
          finalReport: detail.final_report ?? "",
          checkpoints: ckpt.checkpoints,
          executions: detail.sandbox_executions ?? [],
          pendingApproval: openApproval,
          nodeStates: nextNodeStates,
        };
      });

      const view = get().views[threadId];
      if (detail.diff_hash && view && !view.rawDiff) {
        void loadRawDiffFor(threadId);
      }
    } catch {
      // Transient fetch failures are recovered by the next SSE-triggered sync.
    }
  };

  const scheduleSync = (threadId: string, delay = 250) => {
    const existing = syncTimers.get(threadId);
    if (existing) window.clearTimeout(existing);
    syncTimers.set(
      threadId,
      window.setTimeout(() => {
        syncTimers.delete(threadId);
        void syncDetail(threadId);
      }, delay)
    );
  };

  const scheduleFollowupSync = (threadId: string, delay: number) => {
    const id = window.setTimeout(() => {
      followupTimers.delete(id);
      if (get().mode === "live" && get().activeThreadId === threadId) {
        void syncDetail(threadId);
      }
    }, delay);
    followupTimers.add(id);
  };

  const attachLiveStream = (threadId: string) => {
    clearStream();
    unsubscribeStream = subscribeRunStream(threadId, {
      onOpen: () => {
        get()._patchView(threadId, { nodeStates: initialNodeStates(), timeline: [], terminalLines: [] });
      },
      onNodeState: (data) => {
        const node = data.node as AgentNodeId;
        const status = (data.status as NodeRuntimeStatus) || "running";
        const retry = Number(data.retry ?? 0);
        const summary = String(data.summary ?? "");
        const tokenUsed = data.token_used !== undefined ? Number(data.token_used) : undefined;

        get()._patchView(threadId, (v) => ({
          status:
            status === "waiting" ? "awaiting_approval" : isTerminalStatus(v.status) ? v.status : "running",
          retryCount: Math.max(v.retryCount, retry),
          tokenUsed: tokenUsed ?? v.tokenUsed,
          pendingApproval: node === "hitl_gate" && status !== "waiting" ? null : v.pendingApproval,
          nodeStates:
            node in v.nodeStates ? { ...v.nodeStates, [node]: { status, retry, summary } } : v.nodeStates,
          timeline: pushTimeline(v, { event: "node_state", node, status, summary }),
        }));
        if (status !== "running") scheduleSync(threadId);
      },
      onSandboxLog: (data) => {
        const line = String(data.line ?? "");
        const level = (data.level as TerminalLine["level"]) || "info";
        const retry = Number(data.retry ?? 0);
        get()._patchView(threadId, (v) => ({
          terminalLines: [...v.terminalLines, { id: uid("log"), line, level, retry, timestamp: nowTime() }],
        }));
      },
      onHitlInterrupt: (data) => {
        const pending: PendingApproval = {
          approval_id: String(data.approval_id ?? ""),
          patch_diff: String(data.patch_diff ?? ""),
          summary: String(data.summary ?? ""),
          issues_count: Number(data.issues_count ?? 0),
          circuit_breaker_reason: (data.circuit_breaker_reason as string | null) ?? null,
          created_at: new Date().toISOString(),
        };
        get()._patchView(threadId, (v) => {
          const terminal = isTerminalStatus(v.status);
          return {
            status: terminal ? v.status : "awaiting_approval",
            pendingApproval: terminal ? null : pending,
            proposedPatch: pending.patch_diff.startsWith("#") ? v.proposedPatch : pending.patch_diff,
            timeline: pushTimeline(v, {
              event: "hitl_interrupt",
              node: "hitl_gate",
              status: "waiting",
              summary: `等待你审批（${pending.approval_id}）`,
            }),
          };
        });
        const currentView = get().views[threadId];
        const isLiveWaiting = Boolean(currentView && !isTerminalStatus(currentView.status) && currentView.pendingApproval);
        if (isLiveWaiting && get().activeThreadId === threadId && get().seenApprovalId !== pending.approval_id) {
          get().openDrawer("approval");
          set({ seenApprovalId: pending.approval_id });
        }
        void syncDetail(threadId);
        scheduleSync(threadId);
        scheduleFollowupSync(threadId, 900);
      },
      onRunFinished: (data) => {
        const status = (data.status as RunStatus) || "completed";
        const finalReport = String(data.final_report ?? "");
        get()._patchView(threadId, (v) => ({
          status,
          finalReport: finalReport || v.finalReport,
          pendingApproval: null,
          timeline: pushTimeline(v, {
            event: "run_finished",
            status,
            summary: finalReport || `任务结束：${STATUS_LABEL[status] ?? status}`,
          }),
        }));
        if (get().activeThreadId === threadId && get().drawerTab === "approval") {
          set({ drawerOpen: false });
        }
        scheduleSync(threadId, 150);
      },
    });
  };

  return {
    mode: "live",
    backendHealthy: null,
    backendInfo: null,
    runs: [],
    views: {},
    activeThreadId: null,
    workspaces: [],
    defaultWorkspaceRoot: "",

    setMode: (mode) => {
      clearStream();
      clearAllSyncTimers();
      get()._clearMockState();
      set({
        mode,
        runs: [],
        views: {},
        activeThreadId: null,
        drawerOpen: false,
        newRunOpen: false,
        seenApprovalId: null,
        selectedFile: null,
        focusLine: null,
        filePreview: null,
        logModal: CLOSED_LOG_MODAL,
        errorMessage: null,
        notice: mode === "mock" ? "已切换到演示数据（浏览器内模拟完整流程）" : null,
      });
      if (mode === "live") {
        void get().refreshRuns();
        void get().refreshWorkspaces();
      }
    },

    checkBackendAndInit: async (opts) => {
      const silentFallback = opts?.silentFallback ?? false;
      try {
        await initApiBase();
        const health = await apiClient.health();
        set({
          backendHealthy: true,
          backendInfo: `LLM: ${health.llm_provider}${health.llm_model ? ` (${health.llm_model})` : ""} · Sandbox: ${health.sandbox_mode}${health.sandbox_mode === "docker" && health.sandbox_image ? ` (${health.sandbox_image})` : ""}`,
          mode: "live",
          notice: null,
        });
        await Promise.all([get().refreshRuns(), get().refreshWorkspaces()]);
        return true;
      } catch {
        if (silentFallback) return false;
        set({
          backendHealthy: false,
          backendInfo: null,
          mode: "mock",
          notice: "未检测到本地后端，已切换到演示数据",
        });
        return false;
      }
    },

    refreshHealth: async () => {
      try {
        const health = await apiClient.health();
        set({
          backendHealthy: true,
          backendInfo: `LLM: ${health.llm_provider}${health.llm_model ? ` (${health.llm_model})` : ""} · Sandbox: ${health.sandbox_mode}${health.sandbox_mode === "docker" && health.sandbox_image ? ` (${health.sandbox_image})` : ""}`,
        });
      } catch {
        set({ backendHealthy: false, backendInfo: null });
      }
    },

    refreshWorkspaces: async () => {
      if (get().mode !== "live") return;
      try {
        const res = await apiClient.listWorkspaces();
        set({ workspaces: res.workspaces, defaultWorkspaceRoot: res.default_root });
      } catch {
        // Non-blocking
      }
    },

    addWorkspace: async (path) => {
      try {
        const res = await apiClient.addWorkspace(path);
        set({
          workspaces: res.workspaces,
          defaultWorkspaceRoot: res.default_root,
          notice: `已授权本地工作区：${path}`,
        });
        return true;
      } catch (err) {
        set({ errorMessage: errText(err, "添加工作区目录失败") });
        return false;
      }
    },

    removeWorkspace: async (path) => {
      try {
        const res = await apiClient.removeWorkspace(path);
        set({
          workspaces: res.workspaces,
          defaultWorkspaceRoot: res.default_root,
          notice: "已移除授权工作区",
        });
      } catch (err) {
        set({ errorMessage: errText(err, "移除工作区失败") });
      }
    },

    resetDemoRepo: async () => {
      if (get().mode !== "live") {
        set({ notice: "演示模式下每次启动都会使用干净的内置样本" });
        return;
      }
      try {
        const res = await apiClient.resetDemoRepo();
        set({ notice: res.message });
      } catch (err) {
        set({ errorMessage: errText(err, "重置演示仓库失败") });
      }
    },

    refreshRuns: async (silent = false) => {
      if (get().mode !== "live") return;
      try {
        const { runSearch, runStatusFilter, activeThreadId, views } = get();
        const serverRuns = await apiClient.listRuns({
          limit: 50,
          status: runStatusFilter || undefined,
          q: runSearch.trim() || undefined,
        });
        const runs = serverRuns.map((r) => {
          const v = views[r.thread_id];
          return v && r.thread_id === activeThreadId
            ? { ...r, status: v.status, token_used: v.tokenUsed, retry_count: v.retryCount }
            : r;
        });
        set({ runs, backendHealthy: true });
        if (!activeThreadId && runs.length > 0 && !runSearch.trim() && !runStatusFilter) {
          await get().selectRun(runs[0].thread_id);
        }
      } catch (err) {
        set({ backendHealthy: false });
        if (!silent) set({ errorMessage: errText(err, "加载任务列表失败") });
      }
    },

    selectRun: async (threadId) => {
      if (get().mode === "mock") {
        set({
          activeThreadId: threadId,
          drawerOpen: false,
          selectedFile: null,
          filePreview: null,
          focusLine: null,
        });
        return;
      }

      clearStream();
      clearAllSyncTimers();
      const summary = get().runs.find((r) => r.thread_id === threadId);
      const view = createRunView({
        threadId,
        runId: summary?.run_id ?? "",
        repoPath: summary?.repo_path ?? "",
        prId: summary?.pr_id ?? "",
        status: summary?.status ?? "queued",
        tokenUsed: summary?.token_used ?? 0,
        tokenBudget: summary?.token_budget ?? 12000,
        retryCount: summary?.retry_count ?? 0,
        maxRetries: summary?.max_retries ?? 3,
      });
      set((s) => ({
        activeThreadId: threadId,
        views: { ...s.views, [threadId]: view },
        drawerOpen: false,
        selectedFile: null,
        filePreview: null,
        focusLine: null,
      }));

      await syncDetail(threadId);
      if (get().activeThreadId === threadId) attachLiveStream(threadId);
    },

    startRun: async (repoPath, prId, options) => {
      if (get().mode === "mock") {
        get()._startMockRun(repoPath, prId, options);
        return;
      }

      set({ isStarting: true, newRunOpen: false });
      try {
        const created = await apiClient.createRun({
          repo_path: repoPath,
          pr_id: prId,
          diff_spec: options.diffSpec?.trim() || undefined,
          github_pr_url: options.githubPrUrl?.trim() || undefined,
          test_command: options.testCommand?.trim() || undefined,
          token_budget: options.tokenBudget,
          max_retries: options.maxRetries,
        });
        set((s) => ({
          runs: [created, ...s.runs.filter((r) => r.thread_id !== created.thread_id)],
          notice: `已创建任务 ${created.pr_id}（${created.thread_id}）`,
        }));
        await get().selectRun(created.thread_id);
      } catch (err) {
        set({ errorMessage: errText(err, "启动任务失败") });
      } finally {
        set({ isStarting: false });
      }
    },

    cancelRun: async (threadId) => {
      if (get().mode === "mock") {
        get()._cancelMockRun(threadId);
        return;
      }
      try {
        const res = await apiClient.cancelRun(threadId);
        get()._patchView(threadId, { status: res.status, pendingApproval: null });
        set({ notice: res.message });
        await get().refreshRuns(true);
      } catch (err) {
        set({ errorMessage: errText(err, "取消任务失败") });
      }
    },

    deleteRun: async (threadId) => {
      if (get().mode === "mock") {
        get()._deleteMockRun(threadId);
        return;
      }
      try {
        await apiClient.deleteRun(threadId);
        if (get().activeThreadId === threadId) {
          clearStream();
          clearAllSyncTimers();
        }
        set((s) => {
          const runs = s.runs.filter((r) => r.thread_id !== threadId);
          const nextViews = { ...s.views };
          delete nextViews[threadId];
          const wasActive = s.activeThreadId === threadId;
          return {
            runs,
            views: nextViews,
            activeThreadId: wasActive ? (runs[0]?.thread_id ?? null) : s.activeThreadId,
            selectedFile: wasActive ? null : s.selectedFile,
            filePreview: wasActive ? null : s.filePreview,
            notice: "已删除任务及归档日志",
          };
        });
        const nextActive = get().activeThreadId;
        if (nextActive && !get().views[nextActive]) {
          await get().selectRun(nextActive);
        }
      } catch (err) {
        set({ errorMessage: errText(err, "删除任务失败") });
      }
    },

    submitApproval: async (decision, feedback, applyPatch, postGithubReview = false) => {
      const { mode, activeThreadId } = get();
      if (!activeThreadId) return;
      const view = get().views[activeThreadId];
      const pending = view?.pendingApproval;
      if (!view || !pending) return;

      if (decision === "revise" && !feedback.trim()) {
        set({ errorMessage: "打回重修时请先填写修改意见" });
        return;
      }

      set({ isSubmittingApproval: true });

      if (mode === "mock") {
        get()._submitMockApproval(activeThreadId, decision, feedback, applyPatch);
        return;
      }

      try {
        await apiClient.approveRun(activeThreadId, {
          approval_id: pending.approval_id,
          decision,
          feedback,
          apply_patch: decision === "approve" ? applyPatch : undefined,
          post_github_review: decision === "approve" ? postGithubReview : false,
        });
        get()._patchView(activeThreadId, { pendingApproval: null, status: "running" });
        set({
          drawerOpen: false,
          notice:
            decision === "revise"
              ? "已打回，正在按你的意见重新生成补丁"
              : decision === "approve"
                ? "审批已提交，继续执行"
                : "已驳回该补丁",
        });
      } catch (err) {
        set({ errorMessage: errText(err, "提交审批失败") });
      } finally {
        set({ isSubmittingApproval: false });
      }
    },

    replayFromCheckpoint: async (checkpointId, instruction, maxRetries) => {
      const { mode, activeThreadId } = get();
      if (!activeThreadId) return;
      set({ isReplaying: true });

      if (mode === "mock") {
        get()._replayMock(activeThreadId, checkpointId, instruction, maxRetries);
        return;
      }

      try {
        const res = await apiClient.replayRun(activeThreadId, {
          checkpoint_id: checkpointId,
          max_retries: maxRetries,
          instruction_override: instruction,
        });
        await get().refreshRuns(true);
        set({ notice: `已从 ${checkpointId} 分支出新任务 ${res.new_thread_id}` });
        await get().selectRun(res.new_thread_id);
      } catch (err) {
        set({ errorMessage: errText(err, "从快照重跑失败") });
      } finally {
        set({ isReplaying: false });
      }
    },

    selectFile: async (path, line) => {
      const { mode, activeThreadId } = get();
      set({ selectedFile: path, focusLine: line ?? null, bottomTab: "source" });
      if (!activeThreadId) return;

      if (mode === "mock") {
        get()._selectMockFile(activeThreadId, path);
        return;
      }

      set({ filePreviewLoading: true });
      try {
        const res = await apiClient.readRepoFile(activeThreadId, path, 2000);
        if (get().selectedFile === path && get().activeThreadId === activeThreadId) {
          set({ filePreview: { path: res.path, content: res.content, truncated: res.truncated } });
        }
      } catch (err) {
        if (get().selectedFile === path && get().activeThreadId === activeThreadId) {
          set({ filePreview: null, errorMessage: errText(err, `读取 ${path} 失败`) });
        }
      } finally {
        if (get().selectedFile === path && get().activeThreadId === activeThreadId) {
          set({ filePreviewLoading: false });
        }
      }
    },

    loadRawDiff: async () => {
      const { mode, activeThreadId } = get();
      if (mode !== "live" || !activeThreadId) return;
      const view = get().views[activeThreadId];
      if (view?.rawDiff) return;
      set({ rawDiffLoading: true });
      await loadRawDiffFor(activeThreadId);
      set({ rawDiffLoading: false });
    },

    openFullLog: async (execId) => {
      const { mode, activeThreadId } = get();
      if (!activeThreadId) return;
      set({ logModal: { open: true, loading: true, execId, data: null, error: null } });

      if (mode === "mock") {
        get()._openMockFullLog(activeThreadId, execId);
        return;
      }

      try {
        const data = await apiClient.getExecutionLog(activeThreadId, execId);
        set({ logModal: { open: true, loading: false, execId, data, error: null } });
      } catch (err) {
        set({
          logModal: { open: true, loading: false, execId, data: null, error: errText(err, "读取完整日志失败") },
        });
      }
    },
  };
};
