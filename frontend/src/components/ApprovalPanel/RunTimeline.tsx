import { useEffect, useRef } from "react";
import type { RunStatus, TimelineEvent } from "../../api/types";
import { isTerminalStatus, type RunView } from "../../stores/useRunStore";
import { InlineCodeText } from "../common/InlineCodeText";
import { NODE_LABEL, NODE_STATUS_LABEL, NODE_STATUS_TEXT, STATUS_LABEL } from "../common/status";

/** 供抽屉页签计数与时间线共用，避免“显示 12 条但只画了 11 条”的不一致。 */
export function getVisibleTimeline(view: RunView): TimelineEvent[] {
  const terminal = isTerminalStatus(view.status);
  const showConclusion = terminal && Boolean(view.finalReport || view.patchApplied);
  if (!showConclusion) return view.timeline;
  return view.timeline.filter((evt) => !(evt.event === "run_finished" && evt.summary === view.finalReport));
}

const DOT_TONE: Record<string, string> = {
  running: "bg-zinc-200 node-running",
  completed: "bg-emerald-400",
  failed: "bg-rose-400",
  waiting: "bg-amber-400",
  rejected: "bg-rose-400",
  circuit_broken: "bg-orange-400",
};

const REPORT_TONE: Partial<Record<RunStatus, string>> = {
  completed: "border-emerald-400/25 bg-emerald-400/[0.06] text-emerald-200",
  rejected: "border-rose-400/25 bg-rose-400/[0.06] text-rose-200",
  circuit_broken: "border-orange-400/25 bg-orange-400/[0.06] text-orange-200",
  failed: "border-red-400/25 bg-red-400/[0.06] text-red-200",
};

export function RunTimeline({ view }: { view: RunView }) {
  const endRef = useRef<HTMLDivElement | null>(null);
  const events = getVisibleTimeline(view);

  useEffect(() => {
    endRef.current?.scrollIntoView({ block: "end" });
  }, [events.length]);

  const terminal = isTerminalStatus(view.status);
  const showConclusion = terminal && Boolean(view.finalReport || view.patchApplied);

  return (
    <div>
      {view.circuitBreakerReason && (
        <div className="mb-4 rounded-xl border border-orange-400/20 bg-orange-400/[0.06] px-3 py-2 text-xs text-orange-200">
          自动修复已停止：{view.circuitBreakerReason}
        </div>
      )}

      {events.length === 0 && !showConclusion ? (
        <p className="py-10 text-center text-xs text-zinc-500">
          {view.threadId ? "等待第一步开始…" : "启动审查后，每一步的进展会记在这里"}
        </p>
      ) : (
        <ol className="relative space-y-4 before:absolute before:bottom-2 before:left-[5px] before:top-2 before:w-px before:bg-white/[0.07]">
          {events.map((evt) => {
            const title = evt.node
              ? (NODE_LABEL[evt.node] ?? evt.node)
              : evt.event === "system"
                ? "系统"
                : evt.event === "run_finished"
                  ? "结果"
                  : evt.event;
            const dotCls = (evt.status && DOT_TONE[evt.status]) || "bg-zinc-600";
            return (
              <li key={evt.id} className="relative pl-5 text-xs">
                <span className={`absolute left-[2px] top-[5px] h-[7px] w-[7px] rounded-full ${dotCls}`} />
                <div className="flex items-center justify-between gap-2 text-[11px]">
                  <span className="font-medium text-zinc-200">{title}</span>
                  <span className="flex items-center gap-2">
                    {evt.status && (
                      <span className={NODE_STATUS_TEXT[evt.status] ?? "text-zinc-400"}>
                        {NODE_STATUS_LABEL[evt.status] ?? STATUS_LABEL[evt.status as RunStatus] ?? evt.status}
                      </span>
                    )}
                    <span className="font-mono text-zinc-500">{evt.timestamp}</span>
                  </span>
                </div>
                <p className="mt-1 whitespace-pre-wrap break-words text-xs leading-relaxed text-zinc-400">
                  <InlineCodeText text={evt.summary} />
                </p>
              </li>
            );
          })}
        </ol>
      )}

      {showConclusion && (
        <div className={`mt-5 rounded-xl border p-3.5 text-xs ${REPORT_TONE[view.status] ?? REPORT_TONE.completed}`}>
          <div className="font-medium">结论 · {STATUS_LABEL[view.status]}</div>
          {view.finalReport && (
            <p className="mt-1 whitespace-pre-wrap break-words text-xs leading-relaxed text-zinc-200">
              {view.finalReport}
            </p>
          )}
          {view.patchApplied && view.appliedFiles.length > 0 && (
            <div className="mt-1.5 text-[11px] text-emerald-200">
              已写入仓库：<span className="font-mono">{view.appliedFiles.join(", ")}</span>
            </div>
          )}
        </div>
      )}
      <div ref={endRef} />
    </div>
  );
}
