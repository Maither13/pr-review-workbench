import type { SandboxExecutionRecord } from "../../api/types";

const tailLines = (text: string, n: number) => text.split("\n").slice(-n).join("\n");

export function ExecutionsList({
  executions,
  onOpenLog,
}: {
  executions: SandboxExecutionRecord[];
  onOpenLog: (execId: string) => void;
}) {
  if (executions.length === 0) {
    return <div className="flex h-full items-center justify-center text-xs text-zinc-500">还没有跑过测试</div>;
  }

  return (
    <div className="h-full overflow-y-auto px-6 py-2">
      {executions.map((ex, idx) => {
        const passed = ex.exit_code === 0;
        const isLast = idx === executions.length - 1;
        return (
          <details key={ex.exec_id} open={isLast} className="group border-b border-white/[0.06] py-3 text-xs">
            <summary className="flex cursor-pointer list-none items-center gap-3 [&::-webkit-details-marker]:hidden">
              <span className="w-3 text-zinc-600 transition-transform group-open:rotate-90">›</span>
              <span className="text-zinc-400">第 {idx + 1} 次</span>
              <span className={passed ? "text-emerald-300" : "text-rose-300"}>
                {passed ? "通过" : "失败"}
                <span className="ml-1.5 font-mono text-[11px] text-zinc-600">exit {ex.exit_code}</span>
              </span>
              <span className="text-zinc-500">{(ex.duration_ms / 1000).toFixed(1)} s</span>
              <span className="truncate font-mono text-[11px] text-zinc-600" title="容器 / 执行 ID">
                {ex.container_id} · {ex.exec_id}
              </span>
              <button
                type="button"
                onClick={(e) => {
                  e.preventDefault();
                  onOpenLog(ex.exec_id);
                }}
                className="ml-auto shrink-0 text-zinc-400 underline-offset-4 transition-colors hover:text-zinc-100 hover:underline"
              >
                完整日志
              </button>
            </summary>
            <pre className="ml-6 mt-2.5 max-h-48 overflow-auto rounded-lg border border-white/[0.06] bg-[var(--wb-code)] p-3 font-mono text-[11px] leading-5 text-zinc-400">
              {tailLines(ex.log_summary, 12)}
            </pre>
          </details>
        );
      })}
    </div>
  );
}
