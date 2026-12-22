import { useState } from "react";
import { ChevronDown, ChevronRight, Loader2 } from "lucide-react";
import { useRunStore } from "../../stores/useRunStore";

const clamp = (v: number, min: number, max: number) => Math.min(max, Math.max(min, v));

interface NewRunFormProps {
  /** Compact variant used inside the popover dialog; hero variant used on the empty canvas. */
  variant?: "hero" | "dialog";
  onSubmitted?: () => void;
}

export function NewRunForm({ variant = "hero", onSubmitted }: NewRunFormProps) {
  const startRun = useRunStore((s) => s.startRun);
  const isStarting = useRunStore((s) => s.isStarting);

  const [repoPath, setRepoPath] = useState("evals/demo_repo");
  const [prId, setPrId] = useState("PR-42");
  const [tokenBudget, setTokenBudget] = useState(12000);
  const [maxRetries, setMaxRetries] = useState(3);
  const [showAdvanced, setShowAdvanced] = useState(false);

  const inputCls =
    "w-full rounded-lg border border-white/[0.08] bg-[var(--wb-code)] px-3 py-2 font-mono text-[13px] text-zinc-100 placeholder:text-zinc-600 outline-none transition-colors focus:border-white/[0.24]";

  return (
    <form
      className="space-y-4"
      onSubmit={(e) => {
        e.preventDefault();
        onSubmitted?.();
        void startRun(repoPath.trim() || "evals/demo_repo", prId.trim() || "PR-42", {
          tokenBudget: clamp(tokenBudget, 500, 500000),
          maxRetries: clamp(maxRetries, 0, 10),
        });
      }}
    >
      <div className={variant === "hero" ? "grid grid-cols-[1fr_116px] gap-3" : "grid grid-cols-[1fr_120px] gap-3"}>
        <label className="block space-y-1.5">
          <span className="text-xs text-zinc-400">仓库路径</span>
          <input
            value={repoPath}
            onChange={(e) => setRepoPath(e.target.value)}
            placeholder="evals/demo_repo"
            title="相对于服务端工作区的仓库路径"
            className={inputCls}
          />
        </label>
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

      <div>
        <button
          type="button"
          onClick={() => setShowAdvanced((v) => !v)}
          className="flex items-center gap-1 text-xs text-zinc-500 transition-colors hover:text-zinc-300"
        >
          {showAdvanced ? <ChevronDown className="h-3.5 w-3.5" /> : <ChevronRight className="h-3.5 w-3.5" />}
          高级选项
        </button>
        {showAdvanced && (
          <div className="mt-2.5 grid grid-cols-2 gap-3 rounded-lg bg-white/[0.025] p-3">
            <label className="block space-y-1.5">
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
            <label className="block space-y-1.5">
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
