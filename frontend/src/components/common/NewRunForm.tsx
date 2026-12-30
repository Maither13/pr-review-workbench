import { useState } from "react";
import { ChevronDown, ChevronRight, FolderOpen, Loader2, X } from "lucide-react";
import { isTauriRuntime } from "../../api/client";
import { useRunStore } from "../../stores/useRunStore";

const clamp = (v: number, min: number, max: number) => Math.min(max, Math.max(min, v));

interface NewRunFormProps {
  /** Compact variant used inside the popover dialog; hero variant used on the empty canvas. */
  variant?: "hero" | "dialog";
  onSubmitted?: () => void;
}

export function NewRunForm({ variant = "hero", onSubmitted }: NewRunFormProps) {
  const mode = useRunStore((s) => s.mode);
  const startRun = useRunStore((s) => s.startRun);
  const isStarting = useRunStore((s) => s.isStarting);
  const workspaces = useRunStore((s) => s.workspaces);
  const addWorkspace = useRunStore((s) => s.addWorkspace);
  const removeWorkspace = useRunStore((s) => s.removeWorkspace);

  const [repoPath, setRepoPath] = useState("evals/demo_repo");
  const [prId, setPrId] = useState("PR-42");
  const [diffSpec, setDiffSpec] = useState("");
  const [githubPrUrl, setGithubPrUrl] = useState("");
  const [testCommand, setTestCommand] = useState("");
  const [tokenBudget, setTokenBudget] = useState(12000);
  const [maxRetries, setMaxRetries] = useState(3);
  const [showAdvanced, setShowAdvanced] = useState(false);

  const extraWorkspaces = workspaces.filter((w) => !w.is_default);
  const inTauri = isTauriRuntime();

  const handlePickLocalFolder = async () => {
    if (!inTauri) return;
    try {
      const { open } = await import("@tauri-apps/plugin-dialog");
      const picked = await open({
        directory: true,
        multiple: false,
        title: "选择本地 Git 仓库目录",
      });
      if (typeof picked === "string" && picked.trim()) {
        const ok = await addWorkspace(picked);
        if (ok) {
          setRepoPath(picked);
          const leaf = picked.replace(/[\\/]+$/, "").split(/[\\/]/).pop();
          if (leaf && prId === "PR-42") setPrId(`LOCAL-${leaf}`);
        }
      }
    } catch {
      // Dialog cancelled or unavailable
    }
  };

  const isAbsoluteInput = /^([A-Za-z]:[\\/]|\/)/.test(repoPath.trim());
  const alreadyAuthorized = workspaces.some(
    (w) => w.path.toLowerCase() === repoPath.trim().toLowerCase()
  );

  const inputCls =
    "w-full rounded-lg border border-white/[0.08] bg-[var(--wb-code)] px-3 py-2 font-mono text-[13px] text-zinc-100 placeholder:text-zinc-600 outline-none transition-colors focus:border-white/[0.24]";

  return (
    <form
      className="space-y-4"
      onSubmit={(e) => {
        e.preventDefault();
        const trimmedUrl = githubPrUrl.trim();
        const effectiveRepo = repoPath.trim() || (trimmedUrl ? "remote" : "evals/demo_repo");
        onSubmitted?.();
        void startRun(effectiveRepo, prId.trim() || "PR-42", {
          tokenBudget: clamp(tokenBudget, 500, 500000),
          maxRetries: clamp(maxRetries, 0, 10),
          diffSpec: diffSpec.trim() || undefined,
          githubPrUrl: trimmedUrl || undefined,
          testCommand: testCommand.trim() || undefined,
        });
      }}
    >
      <div className={variant === "hero" ? "grid grid-cols-[1fr_116px] gap-3" : "grid grid-cols-[1fr_120px] gap-3"}>
        <div className="space-y-1.5">
          <div className="flex items-center justify-between gap-2">
            <label htmlFor="wb-repo-path" className="text-xs text-zinc-400">
              仓库路径
            </label>
            {mode === "live" && inTauri && (
              <button
                type="button"
                onClick={() => void handlePickLocalFolder()}
                className="flex items-center gap-1 rounded-md border border-white/[0.1] bg-white/[0.04] px-2 py-0.5 text-xs text-zinc-200 transition-colors hover:bg-white/[0.09] hover:text-zinc-100"
              >
                <FolderOpen className="h-3.5 w-3.5 text-zinc-400" />
                选择本机目录
              </button>
            )}
            {mode === "live" && !inTauri && isAbsoluteInput && !alreadyAuthorized && (
              <button
                type="button"
                onClick={() => void addWorkspace(repoPath.trim())}
                className="rounded px-1.5 py-0.5 text-xs text-emerald-300 transition-colors hover:bg-emerald-500/15"
              >
                授权该目录
              </button>
            )}
          </div>
          <input
            id="wb-repo-path"
            value={repoPath}
            onChange={(e) => setRepoPath(e.target.value)}
            placeholder="evals/demo_repo 或本机已授权目录"
            title="支持默认工作区相对路径，或点击选择本机任意 Git 仓库"
            className={inputCls}
          />
        </div>
        <label className="block space-y-1.5">
          <span className="text-xs text-zinc-400">PR 编号</span>
          <input
            value={prId}
            onChange={(e) => setPrId(e.target.value)}
            placeholder="PR-42"
            className={inputCls}
          />
        </label>
      </div>

      {/* Authorized external workspace quick chips */}
      {mode === "live" && extraWorkspaces.length > 0 && (
        <div className="flex flex-wrap items-center gap-1.5">
          <button
            type="button"
            onClick={() => setRepoPath("evals/demo_repo")}
            className={`rounded-md px-2 py-0.5 font-mono text-xs transition-colors ${
              repoPath === "evals/demo_repo"
                ? "bg-white/[0.12] text-zinc-100"
                : "bg-white/[0.04] text-zinc-400 hover:text-zinc-200"
            }`}
          >
            demo_repo
          </button>
          {extraWorkspaces.map((ws) => (
            <span
              key={ws.path}
              className={`inline-flex items-center gap-1 rounded-md px-2 py-0.5 font-mono text-xs ${
                repoPath === ws.path
                  ? "bg-white/[0.12] text-zinc-100"
                  : "bg-white/[0.04] text-zinc-400 hover:text-zinc-200"
              }`}
            >
              <button type="button" onClick={() => setRepoPath(ws.path)} title={ws.path}>
                {ws.label}
              </button>
              <button
                type="button"
                aria-label={`移除工作区 ${ws.label}`}
                onClick={() => void removeWorkspace(ws.path)}
                className="text-zinc-500 hover:text-rose-300"
              >
                <X className="h-2.5 w-2.5" />
              </button>
            </span>
          ))}
        </div>
      )}

      <div>
        <button
          type="button"
          onClick={() => setShowAdvanced((v) => !v)}
          className="flex items-center gap-1 text-xs text-zinc-500 transition-colors hover:text-zinc-300"
        >
          {showAdvanced ? <ChevronDown className="h-3.5 w-3.5" /> : <ChevronRight className="h-3.5 w-3.5" />}
          高级选项（Diff 范围 / GitHub PR / 测试命令 / 预算）
        </button>
        {showAdvanced && (
          <div className="mt-2.5 space-y-3 rounded-lg bg-white/[0.025] p-3">
            <div className="grid grid-cols-2 gap-3">
              <label className="block space-y-1">
                <span className="text-xs text-zinc-400">Git Diff 范围</span>
                <input
                  value={diffSpec}
                  onChange={(e) => setDiffSpec(e.target.value)}
                  placeholder="working_tree / main..HEAD"
                  className={inputCls}
                />
              </label>
              <label className="block space-y-1">
                <span className="text-xs text-zinc-400">自定义测试命令</span>
                <input
                  value={testCommand}
                  onChange={(e) => setTestCommand(e.target.value)}
                  placeholder="留空自动检测 pytest/npm/go"
                  className={inputCls}
                />
              </label>
            </div>
            <label className="block space-y-1">
              <span className="text-xs text-zinc-400">GitHub PR 链接（可选，直接拉取远端 Diff）</span>
              <input
                type="url"
                value={githubPrUrl}
                onChange={(e) => setGithubPrUrl(e.target.value)}
                placeholder="https://github.com/owner/repo/pull/123"
                className={inputCls}
              />
            </label>
            <div className="grid grid-cols-2 gap-3">
              <label className="block space-y-1">
                <span className="text-xs text-zinc-400">Token 预算</span>
                <input
                  type="number"
                  min={500}
                  max={500000}
                  step={500}
                  value={tokenBudget}
                  onChange={(e) => setTokenBudget(Number(e.target.value) || 0)}
                  className={inputCls}
                />
              </label>
              <label className="block space-y-1">
                <span className="text-xs text-zinc-400">最多修复轮数</span>
                <input
                  type="number"
                  min={0}
                  max={10}
                  value={maxRetries}
                  onChange={(e) => setMaxRetries(Number(e.target.value) || 0)}
                  className={inputCls}
                />
              </label>
            </div>
          </div>
        )}
      </div>

      <button
        type="submit"
        disabled={isStarting}
        className="flex w-full items-center justify-center gap-2 rounded-lg bg-zinc-100 px-4 py-2.5 text-[13px] font-medium text-zinc-950 transition-[background-color,transform] hover:bg-white active:scale-[0.98] disabled:opacity-60"
      >
        {isStarting && <Loader2 className="h-4 w-4 animate-spin" />}
        启动审查
      </button>
    </form>
  );
}
