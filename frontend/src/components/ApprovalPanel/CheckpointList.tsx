import { useState } from "react";
import { ChevronDown, ChevronRight, Loader2 } from "lucide-react";
import type { CheckpointItem } from "../../api/types";
import { useRunStore, type RunView } from "../../stores/useRunStore";
import { NODE_LABEL } from "../common/status";

/** Nodes after which the backend can resume directly; others fall back to re-validating from sandbox_runner. */
const RESUMABLE_NODES = new Set(["diff_planner", "code_reviewer", "sandbox_runner", "self_healing_fixer"]);

const num = (v: unknown): number | null => (typeof v === "number" && Number.isFinite(v) ? v : null);

function StateMeta({ state }: { state: Record<string, unknown> }) {
  const parts: string[] = [];
  const retry = num(state.retry_count);
  const tokens = num(state.token_used);
  const exit = num(state.test_exit_code);
  if (retry !== null) parts.push(`修复 ${retry} 轮`);
  if (tokens !== null) parts.push(`${tokens.toLocaleString()} Token`);
  if (exit !== null) parts.push(exit === 0 ? "测试通过" : `测试失败 (exit ${exit})`);
  if (parts.length === 0) return null;
  return <div className="mt-1 text-[11px] text-zinc-500">{parts.join(" · ")}</div>;
}

function ReplayForm({ ckpt, view }: { ckpt: CheckpointItem; view: RunView }) {
  const replayFromCheckpoint = useRunStore((s) => s.replayFromCheckpoint);
  const isReplaying = useRunStore((s) => s.isReplaying);
  const [instruction, setInstruction] = useState("");
  const [maxRetries, setMaxRetries] = useState<number>(num(ckpt.state.max_retries) ?? view.maxRetries);
  const resumable = RESUMABLE_NODES.has(ckpt.node);

  return (
    <div className="mt-2.5 space-y-2.5 rounded-lg bg-white/[0.03] p-3">
      <p className="text-[11px] leading-relaxed text-zinc-400">
        {resumable
          ? `从「${NODE_LABEL[ckpt.node] ?? ckpt.node}」之后继续执行，生成一个新的分支任务。`
          : `「${NODE_LABEL[ckpt.node] ?? ckpt.node}」无法直接续跑，会从「沙箱测试」重新验证。`}
      </p>
      <textarea
        value={instruction}
        onChange={(e) => setInstruction(e.target.value)}
        rows={2}
        placeholder="可选：给自动修复的额外要求"
        className="w-full resize-none rounded-lg border border-white/[0.08] bg-[var(--wb-code)] px-2.5 py-1.5 text-[11px] text-zinc-100 placeholder:text-zinc-600 outline-none focus:border-white/[0.22]"
      />
      <div className="flex items-center justify-between gap-2">
        <label className="flex items-center gap-1.5 text-[11px] text-zinc-400">
          最多修复
          <input
            type="number"
            min={0}
            max={10}
            value={maxRetries}
            onChange={(e) => setMaxRetries(Math.min(10, Math.max(0, Number(e.target.value) || 0)))}
            className="w-12 rounded-md border border-white/[0.08] bg-[var(--wb-code)] px-1.5 py-0.5 font-mono text-[11px] text-zinc-100 outline-none focus:border-white/[0.22]"
          />
        </label>
        <button
          type="button"
          disabled={isReplaying}
          onClick={() => void replayFromCheckpoint(ckpt.checkpoint_id, instruction.trim(), maxRetries)}
          className="flex items-center gap-1.5 rounded-lg bg-zinc-100 px-3 py-1.5 text-[11px] font-medium text-zinc-950 transition-[background-color,transform] hover:bg-white active:scale-[0.96] disabled:opacity-50"
        >
          {isReplaying && <Loader2 className="h-3 w-3 animate-spin" />}
          从这里重跑
        </button>
      </div>
    </div>
  );
}

export function CheckpointList({ view }: { view: RunView }) {
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [showState, setShowState] = useState(false);

  if (view.checkpoints.length === 0) {
    return (
      <p className="py-10 text-center text-xs text-zinc-500">
        每完成一步会在这里留一份快照，可从任意一步重跑
      </p>
    );
  }

  return (
    <div className="space-y-1.5">
      {view.checkpoints.map((ckpt, index) => {
        const selected = ckpt.checkpoint_id === selectedId;
        return (
          <div
            key={ckpt.checkpoint_id}
            className={`rounded-xl border p-3 text-xs transition-colors ${
              selected ? "border-white/[0.12] bg-white/[0.04]" : "border-white/[0.05] bg-white/[0.015] hover:bg-white/[0.03]"
            }`}
          >
            <button
              type="button"
              onClick={() => {
                setSelectedId(selected ? null : ckpt.checkpoint_id);
                setShowState(false);
              }}
              className="w-full text-left"
            >
              <div className="flex items-center justify-between gap-2">
                <span className="flex items-center gap-1.5 font-medium text-zinc-200">
                  {selected ? <ChevronDown className="h-3.5 w-3.5 text-zinc-400" /> : <ChevronRight className="h-3.5 w-3.5 text-zinc-500" />}
                  #{index + 1} {NODE_LABEL[ckpt.node] ?? ckpt.node}
                </span>
                <span className="text-[11px] text-zinc-500">
                  → {ckpt.next_node ? (NODE_LABEL[ckpt.next_node] ?? ckpt.next_node) : "结束"}
                </span>
              </div>
              <div className="mt-1 flex items-center justify-between gap-2 pl-5 font-mono text-[11px] text-zinc-600">
                <span className="truncate">{ckpt.checkpoint_id}</span>
                <span className="shrink-0">
                  {ckpt.created_at ? new Date(ckpt.created_at).toLocaleTimeString("zh-CN", { hour12: false }) : ""}
                </span>
              </div>
              <div className="pl-5">
                <StateMeta state={ckpt.state} />
              </div>
            </button>

            {selected && (
              <div className="pl-5">
                <ReplayForm ckpt={ckpt} view={view} />
                <button
                  type="button"
                  onClick={() => setShowState((v) => !v)}
                  className="mt-2 text-[11px] text-zinc-500 underline-offset-4 transition-colors hover:text-zinc-200 hover:underline"
                >
                  {showState ? "收起原始状态" : "查看原始状态 JSON"}
                </button>
                {showState && (
                  <pre className="mt-1.5 max-h-56 overflow-auto rounded-lg border border-white/[0.06] bg-[var(--wb-code)] p-2.5 font-mono text-[11px] leading-relaxed text-zinc-300">
                    {JSON.stringify(ckpt.state, null, 2)}
                  </pre>
                )}
              </div>
            )}
          </div>
        );
      })}
    </div>
  );
}
