import { useState } from "react";
import { Loader2 } from "lucide-react";
import type { ApprovalDecision } from "../../api/types";
import { useRunStore, type RunView } from "../../stores/useRunStore";
import { InlineCodeText } from "../common/InlineCodeText";

export function HitlApprovalCard({ view }: { view: RunView }) {
  const submitApproval = useRunStore((s) => s.submitApproval);
  const isSubmitting = useRunStore((s) => s.isSubmittingApproval);
  const setBottomTab = useRunStore((s) => s.setBottomTab);
  const [feedback, setFeedback] = useState("");
  const [applyPatch, setApplyPatch] = useState(false);
  const [postGithubReview, setPostGithubReview] = useState(false);

  const pending = view.pendingApproval;
  if (!pending) return null;

  const breakerReason = pending.circuit_breaker_reason ?? view.circuitBreakerReason;
  const hasPatch = pending.patch_diff.trim().length > 0 && !pending.patch_diff.trim().startsWith("#");
  const hasGithubPr = Boolean(view.githubPrUrl?.trim());
  const reviseDisabled = isSubmitting || feedback.trim().length === 0;
  const sandboxStatus = view.nodeStates.sandbox_runner.status;
  const lastExec = view.executions[view.executions.length - 1];
  const testStatus =
    sandboxStatus === "completed"
      ? "通过"
      : sandboxStatus === "failed"
        ? "未通过"
        : lastExec
          ? lastExec.exit_code === 0
            ? "通过"
            : "未通过"
          : "—";
  const testTone =
    testStatus === "通过" ? "text-emerald-300" : testStatus === "未通过" ? "text-rose-300" : "text-zinc-400";

  const submit = (decision: ApprovalDecision) => {
    void submitApproval(
      decision,
      feedback.trim(),
      decision === "approve" && hasPatch && applyPatch,
      decision === "approve" && hasGithubPr && postGithubReview
    );
  };

  return (
    <div className="space-y-4">
      <div>
        <h2 className="text-[15px] font-medium text-zinc-100">
          {breakerReason ? "自动修复已停止，需要你接手" : "等待你确认本次修改"}
        </h2>
        <p className="mt-1 text-xs leading-relaxed text-zinc-400">
          先在左侧检查补丁和源码，再决定批准合入、打回修改或驳回。
        </p>
      </div>

      {/* Concise summary card */}
      <div className="rounded-xl border border-white/[0.07] bg-white/[0.025] p-3.5">
        <p className="whitespace-pre-wrap break-words text-xs leading-relaxed text-zinc-200">
          <InlineCodeText text={pending.summary || "（无摘要）"} />
        </p>

        <div className="mt-3 grid grid-cols-3 gap-2 border-t border-white/[0.06] pt-3">
          <div>
            <div className="text-[11px] text-zinc-500">发现问题</div>
            <div className="mt-0.5 text-sm font-medium text-zinc-100">{pending.issues_count} 处</div>
          </div>
          <div>
            <div className="text-[11px] text-zinc-500">已修复</div>
            <div className="mt-0.5 text-sm font-medium text-zinc-100">
              {view.retryCount} / {view.maxRetries}
            </div>
          </div>
          <div>
            <div className="text-[11px] text-zinc-500">测试结果</div>
            <div className={`mt-0.5 text-sm font-medium ${testTone}`}>
              {testStatus}
            </div>
          </div>
        </div>

        <button
          type="button"
          onClick={() => setBottomTab("patch")}
          className="mt-3 text-xs text-zinc-400 underline-offset-4 transition-colors hover:text-zinc-100 hover:underline"
        >
          {hasPatch ? "定位到左侧补丁 →" : "本次没有生成代码补丁"}
        </button>
      </div>

      {breakerReason && (
        <div className="rounded-xl border border-orange-400/20 bg-orange-400/[0.06] px-3.5 py-2.5 text-xs text-orange-200">
          停止原因：{breakerReason}
        </div>
      )}

      {/* Feedback & options */}
      <div className="space-y-2.5">
        <label className="block space-y-1.5">
          <span className="text-xs text-zinc-400">备注（打回重修时必填）</span>
          <textarea
            value={feedback}
            onChange={(e) => setFeedback(e.target.value)}
            rows={3}
            placeholder="例如：补一行注释说明边界条件…"
            className="w-full resize-none rounded-lg border border-white/[0.08] bg-[var(--wb-code)] px-3 py-2 text-xs leading-relaxed text-zinc-100 placeholder:text-zinc-600 outline-none transition-colors focus:border-white/[0.24]"
          />
        </label>

        <label
          className={`flex cursor-pointer items-center gap-2 text-xs ${hasPatch ? "text-zinc-300" : "cursor-not-allowed text-zinc-600"}`}
          title={hasPatch ? "勾选：批准后校验路径白名单，再把补丁写回目标仓库" : "本次没有可写入的补丁"}
        >
          <input
            type="checkbox"
            checked={hasPatch && applyPatch}
            disabled={!hasPatch}
            onChange={(e) => setApplyPatch(e.target.checked)}
            className="h-3.5 w-3.5 accent-zinc-200"
          />
          批准后同时把补丁写入仓库
        </label>

        {hasGithubPr && (
          <label
            className="flex cursor-pointer items-center gap-2 text-xs text-zinc-300"
            title="需在设置中配置 GitHub Token；仅在勾选并点击批准后调用 GitHub Reviews API"
          >
            <input
              type="checkbox"
              checked={postGithubReview}
              onChange={(e) => setPostGithubReview(e.target.checked)}
              className="h-3.5 w-3.5 accent-zinc-200"
            />
            批准后同步发表 GitHub PR 审查评论
          </label>
        )}
      </div>

      {/* Actions */}
      <div className="space-y-2 pt-1">
        <button
          type="button"
          disabled={isSubmitting}
          onClick={() => submit("approve")}
          className="flex w-full items-center justify-center gap-1.5 rounded-lg bg-zinc-100 px-3 py-2.5 text-xs font-medium text-zinc-950 transition-[background-color,transform] hover:bg-white active:scale-[0.98] disabled:opacity-50"
        >
          {isSubmitting && <Loader2 className="h-3.5 w-3.5 animate-spin" />}
          {applyPatch && hasPatch ? "批准并写入仓库" : "批准"}
        </button>

        <div className="grid grid-cols-2 gap-2">
          <button
            type="button"
            disabled={reviseDisabled}
            title={feedback.trim() ? "按备注里的要求重新生成补丁" : "先在备注里写清楚要怎么改"}
            onClick={() => submit("revise")}
            className="rounded-lg border border-white/[0.1] bg-white/[0.03] px-3 py-2 text-xs font-medium text-zinc-200 transition-[background-color,transform] hover:bg-white/[0.08] active:scale-[0.98] disabled:opacity-40"
          >
            打回重修
          </button>
          <button
            type="button"
            disabled={isSubmitting}
            onClick={() => submit("reject")}
            className="rounded-lg border border-white/[0.08] bg-transparent px-3 py-2 text-xs font-medium text-rose-300 transition-[background-color,transform] hover:bg-rose-400/10 active:scale-[0.98] disabled:opacity-40"
          >
            驳回
          </button>
        </div>
      </div>

      <p className="font-mono text-[11px] text-zinc-500">单号 {pending.approval_id}</p>
    </div>
  );
}
