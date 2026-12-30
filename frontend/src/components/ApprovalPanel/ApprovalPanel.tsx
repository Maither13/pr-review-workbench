import { ExternalLink, PanelRightClose } from "lucide-react";
import { isTerminalStatus, useActiveView, useRunStore, type DrawerTab } from "../../stores/useRunStore";
import { STATUS_LABEL, STATUS_PILL } from "../common/status";
import { CheckpointList } from "./CheckpointList";
import { HitlApprovalCard } from "./HitlApprovalCard";
import { RunTimeline, getVisibleTimeline } from "./RunTimeline";

/** AGY 风格的可收起右侧抽屉：宽屏内嵌，窄屏 (<1080px) 自动切换为覆盖式浮层以保护代码视野。 */
export function ApprovalPanel() {
  const view = useActiveView();
  const drawerOpen = useRunStore((s) => s.drawerOpen);
  const drawerTab = useRunStore((s) => s.drawerTab);
  const setDrawerTab = useRunStore((s) => s.setDrawerTab);
  const closeDrawer = useRunStore((s) => s.closeDrawer);

  const terminal = isTerminalStatus(view.status);
  const showApprovalTab = Boolean(view.pendingApproval) || terminal;
  const visibleEvents = getVisibleTimeline(view);

  const activeTab: DrawerTab =
    drawerTab === "approval" && !showApprovalTab ? "timeline" : drawerTab;

  const tabBtn = (id: DrawerTab, label: string, opts?: { count?: number; dot?: boolean }) => {
    const active = activeTab === id;
    return (
      <button
        type="button"
        onClick={() => setDrawerTab(id)}
        className={`flex shrink-0 items-center gap-1.5 whitespace-nowrap rounded-md px-2.5 py-1 text-xs transition-colors ${
          active ? "bg-white/[0.1] font-medium text-zinc-100" : "text-zinc-400 hover:bg-white/[0.04] hover:text-zinc-200"
        }`}
      >
        {opts?.dot && <span className="h-1.5 w-1.5 rounded-full bg-amber-300" />}
        {label}
        {opts?.count !== undefined && opts.count > 0 && (
          <span className="font-mono text-[11px] text-zinc-500">{opts.count}</span>
        )}
      </button>
    );
  };

  return (
    <>
      {drawerOpen && (
        <div
          aria-hidden
          onClick={closeDrawer}
          className="fixed inset-0 z-20 bg-black/45 min-[1080px]:hidden"
        />
      )}
      <div
        aria-hidden={!drawerOpen}
        className={`drawer-transition shrink-0 overflow-hidden transition-[width,opacity,transform] duration-200 ease-[cubic-bezier(0.2,0,0,1)] max-[1079px]:fixed max-[1079px]:bottom-2.5 max-[1079px]:right-2.5 max-[1079px]:top-12 max-[1079px]:z-30 ${
          drawerOpen
            ? "w-[380px] max-w-[calc(100vw-20px)] opacity-100"
            : "pointer-events-none w-0 opacity-0"
        }`}
      >
        <aside className="flex h-full w-[380px] max-w-full flex-col rounded-xl border border-white/[0.08] bg-[var(--wb-drawer)] shadow-[0_16px_44px_rgba(0,0,0,0.45)]">
          {/* Drawer header */}
          <div className="flex h-11 shrink-0 items-center justify-between gap-2 border-b border-white/[0.06] px-3">
            <div className="flex items-center gap-0.5 rounded-lg bg-white/[0.03] p-0.5">
              {showApprovalTab && tabBtn("approval", view.pendingApproval ? "审批" : "结论", { dot: Boolean(view.pendingApproval) })}
              {tabBtn("timeline", "过程", { count: visibleEvents.length })}
              {tabBtn("checkpoints", "快照", { count: view.checkpoints.length })}
            </div>
            <button
              type="button"
              onClick={closeDrawer}
              aria-label="收起抽屉"
              title="收起 (Esc)"
              className="rounded-lg p-1.5 text-zinc-500 transition-colors hover:bg-white/[0.06] hover:text-zinc-200"
            >
              <PanelRightClose className="h-4 w-4" />
            </button>
          </div>

          {/* Drawer body */}
          <div className="min-h-0 flex-1 overflow-y-auto p-4">
            {activeTab === "approval" && (
              view.pendingApproval ? (
                <HitlApprovalCard key={view.pendingApproval.approval_id} view={view} />
              ) : (
                <div className="space-y-4">
                  <div className="rounded-xl border border-white/[0.07] bg-white/[0.025] p-4">
                    <div className="flex items-center justify-between gap-2">
                      <span className="text-sm font-medium text-zinc-100">本次审查已结束</span>
                      <span className={`rounded-full px-2 py-0.5 text-[11px] font-medium ${STATUS_PILL[view.status]}`}>
                        {STATUS_LABEL[view.status]}
                      </span>
                    </div>
                    {view.finalReport && (
                      <p className="mt-2.5 whitespace-pre-wrap break-words text-xs leading-relaxed text-zinc-300">
                        {view.finalReport}
                      </p>
                    )}
                    {view.patchApplied && view.appliedFiles.length > 0 && (
                      <p className="mt-2.5 text-xs text-emerald-300">
                        已写入仓库：<span className="font-mono">{view.appliedFiles.join(", ")}</span>
                      </p>
                    )}
                    {view.githubReviewPosted && view.githubReviewUrl && (
                      <a
                        href={view.githubReviewUrl}
                        target="_blank"
                        rel="noreferrer"
                        className="mt-2 inline-flex items-center gap-1 text-xs text-sky-300 underline-offset-2 hover:underline"
                      >
                        已发表 GitHub PR 评论 <ExternalLink className="h-3 w-3" />
                      </a>
                    )}
                  </div>

                  <div className="grid grid-cols-2 gap-2">
                    <button
                      type="button"
                      onClick={() => setDrawerTab("timeline")}
                      className="rounded-lg border border-white/[0.07] bg-white/[0.02] px-3 py-2 text-xs text-zinc-300 transition-colors hover:bg-white/[0.06] hover:text-zinc-100"
                    >
                      查看完整过程
                    </button>
                    <button
                      type="button"
                      onClick={() => setDrawerTab("checkpoints")}
                      className="rounded-lg border border-white/[0.07] bg-white/[0.02] px-3 py-2 text-xs text-zinc-300 transition-colors hover:bg-white/[0.06] hover:text-zinc-100"
                    >
                      查看快照重跑
                    </button>
                  </div>
                </div>
              )
            )}

            {activeTab === "timeline" && <RunTimeline view={view} />}
            {activeTab === "checkpoints" && <CheckpointList view={view} />}
          </div>
        </aside>
      </div>
    </>
  );
}
