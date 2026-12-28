import { useMemo, useState } from "react";
import { Braces, ChevronDown, ChevronRight, GitBranch, Plus } from "lucide-react";
import { useActiveView, useRunStore } from "../../stores/useRunStore";
import { RISK_DOT, RUN_DOT, STATUS_LABEL } from "../common/status";

const shortTime = (iso: string) => {
  const d = new Date(iso);
  return Number.isNaN(d.getTime())
    ? ""
    : d.toLocaleString("zh-CN", { hour12: false, month: "2-digit", day: "2-digit", hour: "2-digit", minute: "2-digit" });
};

export function Sidebar() {
  const runs = useRunStore((s) => s.runs);
  const activeThreadId = useRunStore((s) => s.activeThreadId);
  const selectedFile = useRunStore((s) => s.selectedFile);
  const sidebarOpen = useRunStore((s) => s.sidebarOpen);
  const selectRun = useRunStore((s) => s.selectRun);
  const selectFile = useRunStore((s) => s.selectFile);
  const setNewRunOpen = useRunStore((s) => s.setNewRunOpen);
  const view = useActiveView();
  const [showAst, setShowAst] = useState(false);

  const hasRun = Boolean(view.threadId);

  const issueCount = useMemo(() => {
    const map = new Map<string, number>();
    for (const issue of view.reviewIssues) map.set(issue.file_path, (map.get(issue.file_path) ?? 0) + 1);
    return map;
  }, [view.reviewIssues]);

  return (
    <div
      className={`drawer-transition shrink-0 overflow-hidden transition-[width,opacity] duration-200 ease-[cubic-bezier(0.2,0,0,1)] ${
        sidebarOpen ? "w-[236px] opacity-100" : "pointer-events-none w-0 opacity-0"
      }`}
    >
      <aside className="flex h-full w-[236px] flex-col rounded-xl border border-white/[0.06] bg-[var(--wb-surface)]">
        {/* Tasks */}
        <div className={`flex min-h-0 flex-col ${hasRun ? "max-h-[48%] shrink-0 border-b border-white/[0.06]" : "flex-1"}`}>
          <div className="flex items-center justify-between px-3.5 pb-1.5 pt-3 text-[11px] font-medium text-zinc-500">
            <span>审查记录</span>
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

          <div className="min-h-0 flex-1 space-y-0.5 overflow-y-auto px-2 pb-2.5">
            {runs.length === 0 ? (
              <p className="px-2 py-6 text-center text-xs leading-relaxed text-zinc-600">
                暂无审查记录
              </p>
            ) : (
              runs.map((run) => {
                const selected = run.thread_id === activeThreadId;
                const isReplay = run.pr_id.includes("@replay");
                return (
                  <button
                    key={run.thread_id}
                    type="button"
                    onClick={() => !selected && void selectRun(run.thread_id)}
                    className={`w-full rounded-lg px-2.5 py-2 text-left transition-colors ${
                      selected
                        ? "bg-white/[0.08] shadow-[inset_0_1px_0_rgba(255,255,255,0.05)]"
                        : "hover:bg-white/[0.04]"
                    }`}
                  >
                    <div className="flex items-center justify-between gap-2">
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
                );
              })
            )}
          </div>
        </div>

        {/* Changed Files — only shown when a run is open so landing view stays serene */}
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
