import { useMemo, useState } from "react";
import {
  Braces,
  ChevronDown,
  ChevronRight,
  Folder,
  FolderOpen,
  GitBranch,
  Plus,
  RotateCcw,
  Search,
  Square,
  Trash2,
} from "lucide-react";
import type { ChangedFile } from "../../api/types";
import { isTerminalStatus, useActiveView, useRunStore } from "../../stores/useRunStore";
import { RISK_DOT, RUN_DOT, STATUS_LABEL } from "../common/status";

const shortTime = (iso: string) => {
  const d = new Date(iso);
  return Number.isNaN(d.getTime())
    ? ""
    : d.toLocaleString("zh-CN", { hour12: false, month: "2-digit", day: "2-digit", hour: "2-digit", minute: "2-digit" });
};

const FILTER_OPTIONS: { value: string; label: string }[] = [
  { value: "", label: "全部" },
  { value: "running", label: "执行中" },
  { value: "awaiting_approval", label: "待审批" },
  { value: "completed", label: "已完成" },
  { value: "cancelled", label: "已取消" },
  { value: "failed", label: "失败" },
];

export type FileTreeNode =
  | { kind: "dir"; key: string; name: string; children: FileTreeNode[] }
  | { kind: "file"; key: string; name: string; file: ChangedFile };

interface MutableDir {
  key: string;
  name: string;
  dirs: Map<string, MutableDir>;
  files: { key: string; name: string; file: ChangedFile }[];
}

function finalizeDirChildren(dir: MutableDir): FileTreeNode[] {
  const dirNodes: FileTreeNode[] = Array.from(dir.dirs.values())
    .sort((a, b) => a.name.localeCompare(b.name))
    .map((sub) => {
      // Collapse single-child directory chains (e.g. src -> auth => src/auth)
      let cur = sub;
      let mergedName = cur.name;
      while (cur.dirs.size === 1 && cur.files.length === 0) {
        const next = cur.dirs.values().next().value as MutableDir;
        mergedName = `${mergedName}/${next.name}`;
        cur = next;
      }
      return {
        kind: "dir" as const,
        key: cur.key,
        name: mergedName,
        children: finalizeDirChildren(cur),
      };
    });

  const fileNodes: FileTreeNode[] = [...dir.files]
    .sort((a, b) => a.name.localeCompare(b.name))
    .map((f) => ({
      kind: "file" as const,
      key: f.key,
      name: f.name,
      file: f.file,
    }));

  return [...dirNodes, ...fileNodes];
}

/** Builds a compact directory tree from flat changed file paths; optionally wraps root-only files under repo folder. */
export function buildChangedFileTree(files: ChangedFile[], rootFallbackDir?: string): FileTreeNode[] {
  if (files.length === 0) return [];
  const root: MutableDir = { key: "", name: "", dirs: new Map(), files: [] };

  for (const file of files) {
    const normalized = file.path.replace(/\\/g, "/").replace(/^(\.\/|\/)+/, "");
    const parts = normalized.split("/").filter(Boolean);
    if (parts.length === 0) continue;
    const fileName = parts[parts.length - 1];
    let cur = root;
    let prefix = "";
    for (let i = 0; i < parts.length - 1; i += 1) {
      const seg = parts[i];
      prefix = prefix ? `${prefix}/${seg}` : seg;
      let child = cur.dirs.get(seg);
      if (!child) {
        child = { key: prefix, name: seg, dirs: new Map(), files: [] };
        cur.dirs.set(seg, child);
      }
      cur = child;
    }
    cur.files.push({ key: file.path, name: fileName, file });
  }

  const nodes = finalizeDirChildren(root);
  const cleanFallback = rootFallbackDir?.trim().replace(/[\\/]+$/, "").split(/[\\/]/).pop();
  if (cleanFallback && nodes.every((n) => n.kind === "file")) {
    return [{ kind: "dir", key: cleanFallback, name: cleanFallback, children: nodes }];
  }
  return nodes;
}

interface FileTreeListProps {
  nodes: FileTreeNode[];
  threadKey: string;
  selectedFile: string | null;
  issueCount: Map<string, number>;
  collapsedDirs: Record<string, boolean>;
  onToggleDir: (dirStateKey: string) => void;
  onSelectFile: (path: string) => void;
  nested?: boolean;
}

function FileTreeList({
  nodes,
  threadKey,
  selectedFile,
  issueCount,
  collapsedDirs,
  onToggleDir,
  onSelectFile,
  nested = false,
}: FileTreeListProps) {
  return (
    <ul
      role={nested ? "group" : "tree"}
      className={nested ? "relative ml-[15px] mt-0.5" : "space-y-1.5"}
    >
      {nodes.map((node, idx) => {
        const isLast = idx === nodes.length - 1;
        const midTop = node.kind === "dir" ? "top-[17px]" : "top-[14px]";
        const midHeight = node.kind === "dir" ? "h-[17px]" : "h-[14px]";
        const connectors = nested ? (
          <>
            <span
              aria-hidden
              className={`pointer-events-none absolute left-0 top-0 w-px bg-white/[0.1] ${
                isLast ? midHeight : "bottom-0"
              }`}
            />
            <span
              aria-hidden
              className={`pointer-events-none absolute left-0 ${midTop} h-px w-2.5 bg-white/[0.1]`}
            />
          </>
        ) : null;

        if (node.kind === "dir") {
          const stateKey = `${threadKey}:${node.key}`;
          const isCollapsed = Boolean(collapsedDirs[stateKey]);
          return (
            <li
              key={node.key}
              role="treeitem"
              aria-expanded={!isCollapsed}
              className={nested ? `relative pl-3 ${isLast ? "" : "pb-0.5"}` : ""}
            >
              {connectors}
              <button
                type="button"
                aria-expanded={!isCollapsed}
                onClick={() => onToggleDir(stateKey)}
                className="flex w-full items-center gap-2 rounded-lg px-2 py-2 text-left text-[13px] font-medium text-zinc-200 transition-colors hover:bg-white/[0.05] hover:text-zinc-100"
              >
                {isCollapsed ? (
                  <ChevronRight className="h-3.5 w-3.5 shrink-0 text-zinc-500" />
                ) : (
                  <ChevronDown className="h-3.5 w-3.5 shrink-0 text-zinc-400" />
                )}
                {isCollapsed ? (
                  <Folder className="h-4 w-4 shrink-0 text-zinc-400" />
                ) : (
                  <FolderOpen className="h-4 w-4 shrink-0 text-zinc-300" />
                )}
                <span className="truncate font-mono leading-none">{node.name}</span>
              </button>
              {!isCollapsed && (
                <FileTreeList
                  nodes={node.children}
                  threadKey={threadKey}
                  selectedFile={selectedFile}
                  issueCount={issueCount}
                  collapsedDirs={collapsedDirs}
                  onToggleDir={onToggleDir}
                  onSelectFile={onSelectFile}
                  nested
                />
              )}
            </li>
          );
        }

        const { file } = node;
        const selected = file.path === selectedFile;
        const issues = issueCount.get(file.path) ?? 0;
        const tooltip = [
          file.path,
          issues > 0 ? `${issues} 处风险` : "",
          file.summary || "",
        ]
          .filter(Boolean)
          .join(" · ");

        return (
          <li
            key={node.key}
            role="treeitem"
            aria-selected={selected}
            className={nested ? `relative pl-3 ${isLast ? "" : "pb-0.5"}` : ""}
          >
            {connectors}
            <button
              type="button"
              onClick={() => onSelectFile(file.path)}
              title={tooltip}
              className={`flex w-full items-center justify-between gap-2 rounded-md px-2 py-1.5 text-left transition-colors ${
                selected ? "bg-white/[0.09] text-zinc-100" : "text-zinc-200 hover:bg-white/[0.045]"
              }`}
            >
              <span className="flex min-w-0 items-center gap-2">
                <span className={`h-1.5 w-1.5 shrink-0 rounded-full ${RISK_DOT[file.risk]}`} />
                <span className="truncate font-mono text-xs">{node.name}</span>
              </span>
              <span className="flex shrink-0 items-center gap-1.5 font-mono text-xs">
                {issues > 0 && <span className="text-amber-300">{issues}处</span>}
                <span className="text-emerald-400">+{file.additions}</span>
                <span className="text-rose-400">-{file.deletions}</span>
              </span>
            </button>
          </li>
        );
      })}
    </ul>
  );
}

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
  const [collapsedDirs, setCollapsedDirs] = useState<Record<string, boolean>>({});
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

  const fileTree = useMemo(
    () => buildChangedFileTree(view.changedFiles, view.repoPath),
    [view.changedFiles, view.repoPath]
  );

  const toggleDir = (dirStateKey: string) => {
    setCollapsedDirs((prev) => ({ ...prev, [dirStateKey]: !prev[dirStateKey] }));
  };

  return (
    <div
      className={`drawer-transition shrink-0 overflow-hidden transition-[width,opacity] duration-200 ease-[cubic-bezier(0.2,0,0,1)] ${
        sidebarOpen ? "w-[252px] opacity-100" : "pointer-events-none w-0 opacity-0"
      }`}
    >
      <aside className="flex h-full w-[252px] flex-col rounded-xl border border-white/[0.06] bg-[var(--wb-surface)]">
        {/* Tasks */}
        <div
          className={`flex min-h-0 flex-col ${
            hasRun ? "max-h-[50%] shrink-0 border-b border-white/[0.06]" : "flex-1"
          }`}
        >
          <div className="flex items-center justify-between px-3 pb-1.5 pt-3 text-xs font-medium text-zinc-400">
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

          {/* Compact single-row search & status filter */}
          <div className="flex items-center gap-1.5 px-2.5 pb-2">
            <div className="relative min-w-0 flex-1">
              <Search className="pointer-events-none absolute left-2 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-zinc-500" />
              <input
                type="search"
                value={runSearch}
                onChange={(e) => setRunFilter(e.target.value, runStatusFilter)}
                placeholder="搜索…"
                aria-label="搜索任务"
                className="w-full rounded-md border border-white/[0.06] bg-[var(--wb-code)] py-1 pl-7 pr-2 text-xs text-zinc-200 placeholder:text-zinc-500 outline-none focus:border-white/[0.2]"
              />
            </div>
            <select
              value={runStatusFilter}
              onChange={(e) => setRunFilter(runSearch, e.target.value)}
              aria-label="按状态筛选"
              className="w-[72px] shrink-0 rounded-md border border-white/[0.06] bg-[var(--wb-code)] px-1.5 py-1 text-xs text-zinc-400 outline-none focus:border-white/[0.2] focus:text-zinc-200"
            >
              {FILTER_OPTIONS.map((opt) => (
                <option key={opt.value} value={opt.value} className="bg-[#18181b] text-zinc-200">
                  {opt.label}
                </option>
              ))}
            </select>
          </div>

          <div className="min-h-0 flex-1 space-y-1 overflow-y-auto px-2.5 pb-2.5">
            {filteredRuns.length === 0 ? (
              <p className="px-2 py-6 text-center text-xs leading-relaxed text-zinc-500">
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
                      <div className="flex items-center justify-between gap-2">
                        <span className="flex min-w-0 items-center gap-1.5 font-mono text-xs font-medium text-zinc-100">
                          {isReplay && <GitBranch className="h-3 w-3 shrink-0 text-zinc-400" />}
                          <span className="truncate">{run.pr_id}</span>
                        </span>
                        <span
                          className={`h-1.5 w-1.5 shrink-0 rounded-full transition-opacity group-hover:opacity-0 group-focus-within:opacity-0 ${RUN_DOT[run.status]}`}
                        />
                      </div>
                      <div className="mt-0.5 truncate font-mono text-xs text-zinc-500">{run.repo_path}</div>
                      <div className="mt-1 flex items-center justify-between text-xs text-zinc-500">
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

        {/* Collapsible Changed Files Tree */}
        {hasRun && (
          <div className="flex min-h-0 flex-1 flex-col">
            <div className="flex items-center justify-between px-3 pb-1.5 pt-3 text-xs font-medium text-zinc-400">
              <span>变更文件</span>
              {view.changedFiles.length > 0 && (
                <span className="font-mono text-xs text-zinc-500">{view.changedFiles.length}</span>
              )}
            </div>

            <div className="min-h-0 flex-1 overflow-y-auto px-2.5 pb-3">
              {view.changedFiles.length === 0 ? (
                <p className="px-2 py-3 text-xs text-zinc-500">解析中…</p>
              ) : (
                <FileTreeList
                  nodes={fileTree}
                  threadKey={view.threadId ?? "none"}
                  selectedFile={selectedFile}
                  issueCount={issueCount}
                  collapsedDirs={collapsedDirs}
                  onToggleDir={toggleDir}
                  onSelectFile={(path) => void selectFile(path)}
                />
              )}

              {view.astContexts.length > 0 && (
                <div className="mt-2 border-t border-white/[0.05] pt-2">
                  <button
                    type="button"
                    aria-expanded={showAst}
                    onClick={() => setShowAst((v) => !v)}
                    className="flex w-full items-center gap-1.5 rounded-md px-1.5 py-1 text-xs text-zinc-400 transition-colors hover:bg-white/[0.04] hover:text-zinc-200"
                  >
                    {showAst ? <ChevronDown className="h-3.5 w-3.5" /> : <ChevronRight className="h-3.5 w-3.5" />}
                    <Braces className="h-3.5 w-3.5 text-zinc-500" />
                    上下文摘要 ({view.astContexts.length})
                  </button>
                  {showAst && (
                    <div className="mt-1.5 space-y-1.5 px-1">
                      {view.astContexts.map((ctx, idx) => (
                        <pre
                          key={idx}
                          className="whitespace-pre-wrap break-words rounded-lg border border-white/[0.06] bg-[var(--wb-code)] p-2.5 font-mono text-xs leading-relaxed text-zinc-400"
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
