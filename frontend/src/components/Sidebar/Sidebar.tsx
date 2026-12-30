import { useMemo, useState } from "react";
import {
  Braces,
  ChevronDown,
  ChevronRight,
  GitBranch,
  Plus,
  RotateCcw,
  Search,
  Square,
  Trash2,
} from "lucide-react";
import { isTerminalStatus, useActiveView, useRunStore } from "../../stores/useRunStore";
import { RISK_DOT, RUN_DOT, STATUS_LABEL } from "../common/status";

const shortTime = (iso: string) => {
  const d = new Date(iso);
  return Number.isNaN(d.getTime())
    ? ""
    : d.toLocaleString("zh-CN", { hour12: false, month: "2-digit", day: "2-digit", hour: "2-digit", minute: "2-digit" });
};

const FILTER_OPTIONS: { value: string; label: string }[] = [
  { value: "", label: "全部状态" },
  { value: "running", label: "执行中" },
  { value: "awaiting_approval", label: "待审批" },
  { value: "completed", label: "已完成" },
  { value: "cancelled", label: "已取消" },
  { value: "failed", label: "失败" },
];

export function Sidebar() {
  const mode = useRunStore((s) => s.mode);
  const runs = useRunStore((s) => s.runs);
  const activeThreadId = useRunStore((s) => s.activeThreadId);
  const selectedFile = useRunStore((s) => s.selectedFile);
  const sidebarOpen = useRunStore((s) => s.sidebarOpen);
  const runSearch = useRunStore((s) => s.runSearch);
  const runStatusFilter = useRunStore((s) => s.runStatusFilter);
  const selectRun = useRunStore((s) => s.selectRun);
  const cancelRun = useRunStore((s) => s.cancelRun);
  const deleteRun = useRunStore((s) => s.deleteRun);
  const resetDemoRepo = useRunStore((s) => s.resetDemoRepo);
  const setRunFilter = useRunStore((s) => s.setRunFilter);
  const selectFile = useRunStore((s) => s.selectFile);
  const setNewRunOpen = useRunStore((s) => s.setNewRunOpen);
  const view = useActiveView();
  const [showAst, setShowAst] = useState(false);

  const hasRun = Boolean(view.threadId);

  const filteredRuns = useMemo(() => {
    if (mode === "live") return runs;
    const q = runSearch.trim().toLowerCase();
    return runs.filter((r) => {
      if (runStatusFilter && r.status !== runStatusFilter) return false;
      if (q && !`${r.pr_id} ${r.repo_path} ${r.thread_id}`.toLowerCase().includes(q)) return false;
      return true;
    });
  }, [mode, runs, runSearch, runStatusFilter]);

  const issueCount = useMemo(() => {
    const map = new Map<string, number>();
    for (const issue of view.reviewIssues) map.set(issue.file_path, (map.get(issue.file_path) ?? 0) + 1);
    return map;
  }, [view.reviewIssues]);

  return (
    <div
      className={`drawer-transition shrink-0 overflow-hidden transition-[width,opacity] duration-200 ease-[cubic-bezier(0.2,0,0,1)] ${
        sidebarOpen ? "w-[244px] opacity-100" : "pointer-events-none w-0 opacity-0"
      }`}
    >
      <aside className="flex h-full w-[244px] flex-col rounded-xl border border-white/[0.06] bg-[var(--wb-surface)]">
        {/* Tasks */}
        <div className={`flex min-h-0 flex-col ${hasRun ? "max-h-[52%] shrink-0 border-b border-white/[0.06]" : "flex-1"}`}>
          <div className="flex items-center justify-between px-3.5 pb-1.5 pt-3 text-[11px] font-medium text-zinc-500">
            <span>审查记录</span>
            <div className="flex items-center gap-0.5">
              {mode === "live" && (
                <button
                  type="button"
                  onClick={() => void resetDemoRepo()}
                  aria-label="重置演示仓库"
                  title="将 evals/demo_repo 还原为初始基线（含缺陷）"
                  className="rounded-md p-1 text-zinc-500 transition-colors hover:bg-white/[0.06] hover:text-zinc-200"
                >
                  <RotateCcw className="h-3.5 w-3.5" />
                </button>
              )}
              <button
                type="button"
                onClick={() => setNewRunOpen(true)}
                aria-label="新建审查"
                title="新建审查"
                className="rounded-md p-1 text-zinc-500 transition-colors hover:bg-white/[0.06] hover:text-zinc-200"
              >
                <Plus className="h-3.5 w-3.5" />
              </button>
            </div>
          </div>

          {/* Search & status filter */}
          <div className="space-y-1.5 px-2.5 pb-2">
            <div className="relative">
              <Search className="pointer-events-none absolute left-2 top-1/2 h-3 w-3 -translate-y-1/2 text-zinc-500" />
              <input
                type="search"
                value={runSearch}
                onChange={(e) => setRunFilter(e.target.value, runStatusFilter)}
                placeholder="搜索 PR 或路径…"
                aria-label="搜索任务"
                className="w-full rounded-md border border-white/[0.06] bg-[var(--wb-code)] py-1 pl-6 pr-2 text-[11px] text-zinc-200 placeholder:text-zinc-600 outline-none focus:border-white/[0.2]"
              />
            </div>
            <select
              value={runStatusFilter}
              onChange={(e) => setRunFilter(runSearch, e.target.value)}
              aria-label="按状态筛选"
              className="w-full rounded-md border border-white/[0.06] bg-[var(--wb-code)] px-2 py-1 text-[11px] text-zinc-300 outline-none focus:border-white/[0.2]"
            >
              {FILTER_OPTIONS.map((opt) => (
                <option key={opt.value} value={opt.value} className="bg-[#18181b]">
                  {opt.label}
                </option>
              ))}
            </select>
          </div>

          <div className="min-h-0 flex-1 space-y-0.5 overflow-y-auto px-2 pb-2.5">
            {filteredRuns.length === 0 ? (
              <p className="px-2 py-6 text-center text-xs leading-relaxed text-zinc-600">
                暂无匹配记录
              </p>
            ) : (
              filteredRuns.map((run) => {
                const selected = run.thread_id === activeThreadId;
                const isReplay = run.pr_id.includes("@replay");
                const canCancel = !isTerminalStatus(run.status);
                return (
                  <div
                    key={run.thread_id}
                    className={`group relative rounded-lg transition-colors ${
                      selected
                        ? "bg-white/[0.08] shadow-[inset_0_1px_0_rgba(255,255,255,0.05)]"
                        : "hover:bg-white/[0.04]"
                    }`}
                  >
                    <button
                      type="button"
                      onClick={() => !selected && void selectRun(run.thread_id)}
                      className="w-full px-2.5 py-2 text-left"
                    >
                      <div className="flex items-center justify-between gap-2 pr-10">
                        <span className="flex min-w-0 items-center gap-1.5 font-mono text-xs font-medium text-zinc-100">
                          {isReplay && <GitBranch className="h-3 w-3 shrink-0 text-zinc-400" />}
                          <span className="truncate">{run.pr_id}</span>
                        </span>
                        <span className={`h-1.5 w-1.5 shrink-0 rounded-full ${RUN_DOT[run.status]}`} />
                      </div>
                      <div className="mt-0.5 truncate font-mono text-[11px] text-zinc-500">{run.repo_path}</div>
                      <div className="mt-1 flex items-center justify-between text-[11px] text-zinc-500">
                        <span>{STATUS_LABEL[run.status]}</span>
                        <span className="font-mono text-zinc-500">{shortTime(run.created_at)}</span>
                      </div>
                    </button>

                    <div className="absolute right-1.5 top-1.5 flex items-center gap-0.5 opacity-0 transition-opacity group-hover:opacity-100 focus-within:opacity-100">
                      {canCancel && (
                        <button
                          type="button"
                          onClick={(e) => {
                            e.stopPropagation();
                            void cancelRun(run.thread_id);
                          }}
                          aria-label={`中止任务 ${run.pr_id}`}
                          title="中止运行中任务"
                          className="rounded p-1 text-zinc-400 hover:bg-amber-500/15 hover:text-amber-300"
                        >
                          <Square className="h-3 w-3" />
                        </button>
                      )}
                      <button
                        type="button"
                        onClick={(e) => {
                          e.stopPropagation();
                          void deleteRun(run.thread_id);
                        }}
                        aria-label={`删除任务 ${run.pr_id}`}
                        title="删除任务及归档日志"
                        className="rounded p-1 text-zinc-400 hover:bg-rose-500/15 hover:text-rose-300"
                      >
                        <Trash2 className="h-3 w-3" />
                      </button>
                    </div>
                  </div>
                );
              })
            )}
          </div>
        </div>

        {/* Changed Files */}
        {hasRun && (
          <div className="flex min-h-0 flex-1 flex-col">
            <div className="flex items-center justify-between px-3.5 pb-1.5 pt-3 text-[11px] font-medium text-zinc-500">
              <span>变更文件</span>
              {view.changedFiles.length > 0 && (
                <span className="font-mono text-zinc-500">{view.changedFiles.length}</span>
              )}
            </div>

            <div className="min-h-0 flex-1 space-y-0.5 overflow-y-auto px-2 pb-3">
              {view.changedFiles.length === 0 ? (
                <p className="px-2 py-3 text-[11px] text-zinc-600">解析中…</p>
              ) : (
                view.changedFiles.map((file) => {
                  const selected = file.path === selectedFile;
                  const issues = issueCount.get(file.path) ?? 0;
                  return (
                    <button
                      key={file.path}
                      type="button"
                      onClick={() => void selectFile(file.path)}
                      title="在源码中预览"
                      className={`w-full rounded-lg px-2.5 py-2 text-left transition-colors ${
                        selected ? "bg-white/[0.08]" : "hover:bg-white/[0.04]"
                      }`}
                    >
                      <div className="flex items-center justify-between gap-2">
                        <div className="flex min-w-0 items-center gap-1.5">
                          <span className={`h-1.5 w-1.5 shrink-0 rounded-full ${RISK_DOT[file.risk]}`} />
                          <span className="truncate font-mono text-[11px] text-zinc-200">{file.path}</span>
                        </div>
                        <span className="shrink-0 font-mono text-[11px] text-zinc-500">
                          <span className="text-emerald-400">+{file.additions}</span>{" "}
                          <span className="text-rose-400">-{file.deletions}</span>
                        </span>
                      </div>
                      {(file.summary || issues > 0) && (
                        <div className="mt-1 flex items-start justify-between gap-2 pl-3">
                          <p className="line-clamp-1 text-[11px] text-zinc-500">{file.summary}</p>
                          {issues > 0 && (
                            <span className="shrink-0 text-[11px] text-amber-300">{issues} 处</span>
                          )}
                        </div>
                      )}
                    </button>
                  );
                })
              )}

              {view.astContexts.length > 0 && (
                <div className="pt-2">
                  <button
                    type="button"
                    onClick={() => setShowAst((v) => !v)}
                    className="flex w-full items-center gap-1.5 rounded-md px-2 py-1 text-[11px] text-zinc-500 transition-colors hover:text-zinc-300"
                  >
                    {showAst ? <ChevronDown className="h-3 w-3" /> : <ChevronRight className="h-3 w-3" />}
                    <Braces className="h-3 w-3" />
                    上下文摘要 ({view.astContexts.length})
                  </button>
                  {showAst && (
                    <div className="mt-1 space-y-1.5 px-1">
                      {view.astContexts.map((ctx, idx) => (
                        <pre
                          key={idx}
                          className="whitespace-pre-wrap break-words rounded-lg border border-white/[0.06] bg-[var(--wb-code)] p-2.5 font-mono text-[11px] leading-relaxed text-zinc-400"
                        >
                          {ctx}
                        </pre>
                      ))}
                    </div>
                  )}
                </div>
              )}
            </div>
          </div>
        )}
      </aside>
    </div>
  );
}
