import { useEffect } from "react";
import { isTauriRuntime } from "./api/client";
import { ApprovalPanel } from "./components/ApprovalPanel/ApprovalPanel";
import { DiffTerminal } from "./components/DiffTerminal/DiffTerminal";
import { FlowCanvas } from "./components/FlowCanvas/FlowCanvas";
import { Sidebar } from "./components/Sidebar/Sidebar";
import { TopBar } from "./components/TopBar";
import { LLMSettingsModal } from "./components/common/LLMSettingsModal";
import { LogModal } from "./components/common/LogModal";
import { NewRunModal } from "./components/common/NewRunModal";
import { Toasts } from "./components/common/Toasts";
import { useRunStore } from "./stores/useRunStore";

/** Background poll so runs created/finished elsewhere (other tabs, replays) show up in the sidebar. */
const RUNS_POLL_MS = 8000;

export default function App() {
  const checkBackendAndInit = useRunStore((s) => s.checkBackendAndInit);
  const mode = useRunStore((s) => s.mode);
  const refreshRuns = useRunStore((s) => s.refreshRuns);
  const sidebarOpen = useRunStore((s) => s.sidebarOpen);
  const drawerOpen = useRunStore((s) => s.drawerOpen);
  const closeDrawer = useRunStore((s) => s.closeDrawer);
  const setSidebarOpen = useRunStore((s) => s.setSidebarOpen);

  useEffect(() => {
    const isTauri = isTauriRuntime();
    if (!isTauri) {
      void checkBackendAndInit();
      return;
    }

    // In bundled Tauri mode, silently wait for the Python sidecar to warm up without flashing an offline toast.
    let cancelled = false;
    let attempts = 0;
    const maxAttempts = 25;

    const probe = async () => {
      attempts += 1;
      const ready = await checkBackendAndInit({ silentFallback: attempts < maxAttempts });
      if (cancelled || ready || attempts >= maxAttempts) {
        window.clearInterval(retry);
      }
    };

    const retry = window.setInterval(() => {
      void probe();
    }, 1000);
    void probe();

    return () => {
      cancelled = true;
      window.clearInterval(retry);
    };
  }, [checkBackendAndInit]);

  useEffect(() => {
    if (mode !== "live") return;
    const timer = window.setInterval(() => {
      if (document.visibilityState === "visible") void refreshRuns(true);
    }, RUNS_POLL_MS);
    return () => window.clearInterval(timer);
  }, [mode, refreshRuns]);

  // Keep center code pane wide on narrow / high-DPI viewports (<1280px).
  useEffect(() => {
    const handleResize = () => {
      const state = useRunStore.getState();
      if (window.innerWidth < 1280 && state.sidebarOpen && state.drawerOpen) {
        setSidebarOpen(false);
      }
    };
    handleResize();
    window.addEventListener("resize", handleResize);
    return () => window.removeEventListener("resize", handleResize);
  }, [setSidebarOpen]);

  useEffect(() => {
    if (!drawerOpen) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key !== "Escape") return;
      const { logModal, newRunOpen, settingsOpen } = useRunStore.getState();
      if (logModal.open || newRunOpen || settingsOpen) return;
      closeDrawer();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [drawerOpen, closeDrawer]);

  return (
    <div className="flex h-screen w-screen flex-col overflow-hidden bg-[var(--wb-canvas)] text-[var(--wb-text)]">
      <TopBar />
      <main className="relative flex min-h-0 flex-1 overflow-hidden px-2.5 pb-2.5">
        <Sidebar />
        <div
          className={`flex min-w-0 flex-1 flex-col overflow-hidden rounded-xl border border-white/[0.06] bg-[var(--wb-surface)] ${
            sidebarOpen ? "ml-2.5" : ""
          } ${drawerOpen ? "min-[1080px]:mr-2.5" : ""}`}
        >
          <FlowCanvas />
          <DiffTerminal />
        </div>
        <ApprovalPanel />
      </main>
      <NewRunModal />
      <LLMSettingsModal />
      <LogModal />
      <Toasts />
    </div>
  );
}
