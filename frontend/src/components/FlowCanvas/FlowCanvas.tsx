import { Fragment } from "react";
import { Check } from "lucide-react";
import type { NodeRuntimeStatus } from "../../api/types";
import { useActiveView, useRunStore } from "../../stores/useRunStore";
import { InlineCodeText } from "../common/InlineCodeText";
import { NODE_LABEL, NODE_SHORT_LABEL, STATUS_LABEL, STATUS_PILL } from "../common/status";

type StepId = "diff_planner" | "code_reviewer" | "sandbox_runner" | "self_healing_fixer" | "hitl_gate";

const STEPS: { id: StepId; hint: string }[] = [
  { id: "diff_planner", hint: "读取 PR 改动并提取涉及的函数" },
  { id: "code_reviewer", hint: "静态缺陷与安全审查" },
  { id: "sandbox_runner", hint: "在隔离容器里跑测试" },
  { id: "self_healing_fixer", hint: "根据测试报错生成最小补丁" },
  { id: "hitl_gate", hint: "合入前由你确认" },
];

const TEXT_TONE: Record<NodeRuntimeStatus, string> = {
  idle: "text-zinc-600",
  running: "text-zinc-100 font-medium",
  completed: "text-zinc-300",
  failed: "text-rose-300 font-medium",
  waiting: "text-amber-200 font-medium",
};

/** 简洁的任务概览头部与 5 步进度条，把当前状态一眼说清楚。 */
export function FlowCanvas() {
  const view = useActiveView();
  const drawerOpen = useRunStore((s) => s.drawerOpen);
  const openDrawer = useRunStore((s) => s.openDrawer);
  const { nodeStates } = view;

  if (!view.threadId) return null;

  const activeStep =
    STEPS.find((s) => nodeStates[s.id].status === "waiting") ??
    STEPS.find((s) => nodeStates[s.id].status === "running") ??
    STEPS.find((s) => nodeStates[s.id].status === "failed");
  const activeSummary = activeStep ? nodeStates[activeStep.id].summary : "";

  return (
    <section className="shrink-0 border-b border-white/[0.06] px-6 pb-4 pt-5">
      {/* Title row */}
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="flex min-w-0 items-center gap-2.5">
          <h1 className="truncate font-mono text-[15px] font-medium tracking-tight text-zinc-100">
            {view.prId || view.threadId}
          </h1>
          <span className="truncate font-mono text-xs text-zinc-500">{view.repoPath}</span>
          <span className={`shrink-0 rounded-full px-2 py-0.5 text-[11px] font-medium ${STATUS_PILL[view.status]}`}>
            {STATUS_LABEL[view.status]}
          </span>
        </div>

        <div className="flex items-center gap-3 text-[11px] text-zinc-500">
          {view.retryCount > 0 && <span>修复第 {view.retryCount} / {view.maxRetries} 轮</span>}
          <span title={view.cacheHit ? "已命中缓存" : undefined}>
            {view.tokenUsed.toLocaleString()} / {view.tokenBudget.toLocaleString()} Token
            {view.cacheHit && " · 缓存"}
          </span>
        </div>
      </div>

      {/* Horizontal 5-step progress rail */}
      <ol className="mt-4 flex items-center gap-1">
        {STEPS.map(({ id, hint }, idx) => {
          const status = nodeStates[id].status;
          const prevDone = idx > 0 && nodeStates[STEPS[idx - 1].id].status === "completed";
          return (
            <Fragment key={id}>
              {idx > 0 && (
                <li
                  aria-hidden
                  className={`mx-2 h-px min-w-4 flex-1 transition-colors ${
                    prevDone ? "bg-emerald-400/35" : "bg-white/[0.08]"
                  }`}
                />
              )}
              <li className="flex shrink-0 items-center gap-2" title={`${NODE_LABEL[id]} · ${hint}`}>
                {status === "completed" ? (
                  <span className="flex h-4 w-4 items-center justify-center rounded-full bg-emerald-400/15 text-emerald-300">
                    <Check className="h-2.5 w-2.5" strokeWidth={2.5} />
                  </span>
                ) : status === "running" ? (
                  <span className="h-2.5 w-2.5 rounded-full bg-zinc-200 ring-4 ring-white/[0.08] node-running" />
                ) : status === "waiting" ? (
                  <span className="h-2.5 w-2.5 rounded-full bg-amber-400 ring-4 ring-amber-400/15" />
                ) : status === "failed" ? (
                  <span className="h-2.5 w-2.5 rounded-full bg-rose-400 ring-4 ring-rose-400/15" />
                ) : (
                  <span className="h-2 w-2 rounded-full bg-zinc-700" />
                )}
                <span className={`whitespace-nowrap text-xs ${TEXT_TONE[status]}`}>
                  {NODE_SHORT_LABEL[id]}
                </span>
              </li>
            </Fragment>
          );
        })}
      </ol>

      {/* One plain sentence describing the active step (no truncation mess) */}
      {activeStep && activeSummary && !view.pendingApproval && (
        <p className="mt-2.5 text-xs text-zinc-400">
          <InlineCodeText text={activeSummary} />
        </p>
      )}

      {/* Calm callout bar when approval is pending and the right drawer is closed */}
      {view.pendingApproval && !drawerOpen && (
        <div className="mt-3.5 flex items-center justify-between gap-4 rounded-xl border border-amber-400/20 bg-amber-400/[0.06] px-4 py-2.5">
          <div className="min-w-0">
            <span className="text-xs font-medium text-amber-200">等待你审批</span>
            <span className="ml-2 text-xs text-zinc-300">
              <InlineCodeText text={view.pendingApproval.summary} />
            </span>
          </div>
          <button
            type="button"
            onClick={() => openDrawer("approval")}
            className="shrink-0 rounded-lg bg-zinc-100 px-3 py-1.5 text-xs font-medium text-zinc-950 transition-[background-color,transform] hover:bg-white active:scale-[0.96]"
          >
            打开审批
          </button>
        </div>
      )}
    </section>
  );
}
