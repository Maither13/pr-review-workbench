import { CLOSED_LOG_MODAL, type SliceCreator, type UiSlice } from "./types";

const isNarrowViewport = () => typeof window !== "undefined" && window.innerWidth < 1280;

export const createUiSlice: SliceCreator<UiSlice> = (set, get) => ({
  bottomTab: "patch",
  sidebarOpen: true,
  drawerOpen: false,
  drawerTab: "timeline",
  newRunOpen: false,
  settingsOpen: false,
  seenApprovalId: null,
  selectedFile: null,
  focusLine: null,
  filePreview: null,
  filePreviewLoading: false,
  rawDiffLoading: false,
  logModal: CLOSED_LOG_MODAL,
  runSearch: "",
  runStatusFilter: "",
  isStarting: false,
  isSubmittingApproval: false,
  isReplaying: false,
  errorMessage: null,
  notice: null,

  setBottomTab: (tab) => {
    set({ bottomTab: tab });
    if (tab === "raw") void get().loadRawDiff();
  },

  toggleSidebar: () =>
    set((s) => {
      const next = !s.sidebarOpen;
      // On narrow viewports (<1280px), keep sidebar and right drawer mutually exclusive so code area stays wide.
      return next && isNarrowViewport()
        ? { sidebarOpen: true, drawerOpen: false }
        : { sidebarOpen: next };
    }),

  setSidebarOpen: (open) => set({ sidebarOpen: open }),

  openDrawer: (tab) =>
    set((s) => ({
      drawerOpen: true,
      drawerTab: tab ?? s.drawerTab,
      sidebarOpen: isNarrowViewport() ? false : s.sidebarOpen,
    })),

  closeDrawer: () => set({ drawerOpen: false }),

  toggleDrawer: (tab) =>
    set((s) => {
      if (!s.drawerOpen) {
        return {
          drawerOpen: true,
          drawerTab: tab ?? s.drawerTab,
          sidebarOpen: isNarrowViewport() ? false : s.sidebarOpen,
        };
      }
      if (tab && s.drawerTab !== tab) return { drawerTab: tab };
      return { drawerOpen: false };
    }),

  setDrawerTab: (tab) => set({ drawerTab: tab }),
  setNewRunOpen: (open) => set({ newRunOpen: open }),
  setSettingsOpen: (open) => set({ settingsOpen: open }),

  setRunFilter: (runSearch, runStatusFilter) => {
    set({ runSearch, runStatusFilter });
    if (get().mode === "live") {
      void get().refreshRuns(true);
    }
  },

  closeLogModal: () => set({ logModal: CLOSED_LOG_MODAL }),
  dismissError: () => set({ errorMessage: null }),
  dismissNotice: () => set({ notice: null }),
});
