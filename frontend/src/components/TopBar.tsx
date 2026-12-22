import { PanelLeft, PanelRight, Plus, RefreshCw, Settings } from "lucide-react";
import { useActiveView, useRunStore } from "../stores/useRunStore";
import { STATUS_DOT, STATUS_LABEL } from "./common/status";

export function TopBar() {
  const mode = useRunStore((s) => s.mode);
  const backendHealthy = useRunStore((s) => s.backendHealthy);
  const backendInfo = useRunStore((s) => s.backendInfo);
  const sidebarOpen = useRunStore((s) => s.sidebarOpen);
  const drawerOpen = useRunStore((s) => s.drawerOpen);
  const drawerTab = useRunStore((s) => s.drawerTab);
  const setMode = useRunStore((s) => s.setMode);
  const refreshRuns = useRunStore((s) => s.refreshRuns);
  const toggleSidebar = useRunStore((s) => s.toggleSidebar);
  const toggleDrawer = useRunStore((s) => s.toggleDrawer);
  const setNewRunOpen = useRunStore((s) => s.setNewRunOpen);
  const setSettingsOpen = useRunStore((s) => s.setSettingsOpen);
  const view = useActiveView();

  const hasRun = Boolean(view.threadId);
  const hasPending = Boolean(view.pendingApproval);
  const healthDot =
    backendHealthy === true ? "bg-emerald-400" : backendHealthy === false ? "bg-rose-400" : "bg-zinc-500";
  const healthTitle =
    backendHealthy === true
      ? `后端在线${backendInfo ? ` · ${backendInfo}` : ""}`
      : backendHealthy === false
        ? "后端离线"
        : "正在检测后端连接";

  const paneBtnCls = (active: boolean) =>
    `flex items-center gap-1.5 rounded-md px-2.5 py-1 text-xs transition-colors ${
      active ? "bg-white/[0.09] text-zinc-100" : "text-zinc-400 hover:bg-white/[0.05] hover:text-zinc-200"
    }`;

  return (
    <header className="flex h-12 shrink-0 items-center justify-between gap-4 px-3 text-xs">
      {/* Left: sidebar toggle, title, mode switcher */}
      <div className="flex items-center gap-3">
        <button
          type="button"
          onClick={toggleSidebar}
          aria-label={sidebarOpen ? "收起左侧栏" : "展开左侧栏"}
          title={sidebarOpen ? "收起左侧栏" : "展开左侧栏"}
          className={`rounded-lg p-1.5 transition-colors ${
            sidebarOpen ? "text-zinc-300 hover:bg-white/[0.06]" : "text-zinc-500 hover:bg-white/[0.06] hover:text-zinc-200"
          }`}
        >
          <PanelLeft className="h-4 w-4" />
        </button>

        <span className="select-none text-[13px] font-medium tracking-tight text-zinc-100">PR Review</span>

        <div className="flex items-center rounded-lg bg-white/[0.04] p-0.5 ring-1 ring-white/[0.06]">
          <button
            type="button"
            onClick={() => mode !== "live" && setMode("live")}
            title={healthTitle}
            className={`flex items-center gap-1.5 rounded-md px-2.5 py-1 text-[11px] transition-colors ${
              mode === "live" ? "bg-white/[0.1] font-medium text-zinc-100" : "text-zinc-500 hover:text-zinc-300"
            }`}
          >
            <span className={`h-1.5 w-1.5 rounded-full ${healthDot}`} />
            实时后端
          </button>
          <button
            type="button"
            onClick={() => mode !== "mock" && setMode("mock")}
            className={`rounded-md px-2.5 py-1 text-[11px] transition-colors ${
              mode === "mock" ? "bg-white/[0.1] font-medium text-zinc-100" : "text-zinc-500 hover:text-zinc-300"
            }`}
          >
            演示数据
          </button>
        </div>
      </div>

      {/* Right: actions & AGY-style drawer toggles */}
      <div className="flex items-center gap-2">
        {hasRun && (
          <button
            type="button"
            onClick={() => setNewRunOpen(true)}
            className="flex items-center gap-1 rounded-lg border border-white/[0.08] bg-white/[0.04] px-2.5 py-1.5 text-xs text-zinc-200 transition-[background-color,transform] hover:bg-white/[0.08] active:scale-[0.96]"
          >
            <Plus className="h-3.5 w-3.5 text-zinc-400" />
            新建审查
          </button>
        )}

        {mode === "live" && (
          <button
            type="button"
            onClick={() => void refreshRuns()}
            aria-label="刷新任务列表"
            title="刷新任务列表"
            className="rounded-lg p-1.5 text-zinc-500 transition-colors hover:bg-white/[0.06] hover:text-zinc-200"
          >
            <RefreshCw className="h-3.5 w-3.5" />
          </button>
        )}

        <button
          type="button"
          onClick={() => setSettingsOpen(true)}
          aria-label="模型与 API 密钥设置"
          title={`模型与 API 密钥设置${backendInfo ? ` · ${backendInfo}` : ""}`}
          className="rounded-lg p-1.5 text-zinc-500 transition-colors hover:bg-white/[0.06] hover:text-zinc-200"
        >
          <Settings className="h-3.5 w-3.5" />
        </button>

        {hasRun && (
          <>
            <div className="mx-1 h-4 w-px bg-white/[0.08]" aria-hidden />

            {hasPending && !(drawerOpen && drawerTab === "approval") && (
              <button
                type="button"
                onClick={() => toggleDrawer("approval")}
                className="flex items-center gap-1.5 rounded-lg bg-amber-400/15 px-2.5 py-1 text-xs font-medium text-amber-200 ring-1 ring-amber-400/25 transition-[background-color,transform] hover:bg-amber-400/22 active:scale-[0.96]"
              >
                <span className="h-1.5 w-1.5 rounded-full bg-amber-300" />
                待你审批
              </button>
            )}

            <div className="flex items-center gap-0.5 rounded-lg bg-white/[0.03] p-0.5">
              <button
                type="button"
                onClick={() => toggleDrawer("timeline")}
                className={paneBtnCls(drawerOpen && drawerTab === "timeline")}
              >
                {view.status === "running" && <span className={`h-1.5 w-1.5 rounded-full ${STATUS_DOT.running}`} />}
                过程
              </button>
              <button
                type="button"
                onClick={() => toggleDrawer("checkpoints")}
                className={paneBtnCls(drawerOpen && drawerTab === "checkpoints")}
              >
                快照
              </button>
            </div>

            <button
              type="button"
              onClick={() => toggleDrawer()}
              aria-label={drawerOpen ? "收起右侧抽屉" : "展开右侧抽屉"}
              title={`${drawerOpen ? "收起右侧抽屉" : "展开右侧抽屉"} · ${STATUS_LABEL[view.status]}`}
              className={`rounded-lg p-1.5 transition-colors ${
                drawerOpen ? "bg-white/[0.08] text-zinc-100" : "text-zinc-500 hover:bg-white/[0.06] hover:text-zinc-200"
              }`}
            >
              <PanelRight className="h-4 w-4" />
            </button>
          </>
        )}
      </div>
    </header>
  );
}
