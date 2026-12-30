import { create } from "zustand";
import { createLiveSlice } from "./slices/liveSlice";
import { createMockSlice } from "./slices/mockSlice";
import { EMPTY_VIEW, type RunView, type WorkbenchStore } from "./slices/types";
import { createUiSlice } from "./slices/uiSlice";

export {
  CLOSED_LOG_MODAL,
  EMPTY_VIEW,
  createRunView,
  initialNodeStates,
  isTerminalStatus,
} from "./slices/types";
export type {
  BottomTab,
  DrawerTab,
  FilePreview,
  LogModalState,
  NodeViewState,
  RunOptions,
  RunView,
  WorkbenchMode,
  WorkbenchStore,
} from "./slices/types";

export const useRunStore = create<WorkbenchStore>((set, get, store) => ({
  ...createUiSlice(set, get, store),
  ...createLiveSlice(set, get, store),
  ...createMockSlice(set, get, store),
  _patchView: (threadId, updater) => {
    set((state) => {
      const current = state.views[threadId];
      if (!current) return {};
      const partial = typeof updater === "function" ? updater(current) : updater;
      const next: RunView = { ...current, ...partial };
      const runs = state.runs.map((r) =>
        r.thread_id === threadId
          ? {
              ...r,
              status: next.status,
              token_used: next.tokenUsed,
              retry_count: next.retryCount,
              max_retries: next.maxRetries,
            }
          : r
      );
      return { views: { ...state.views, [threadId]: next }, runs };
    });
  },
}));

/** Selector hook returning the view of the active run (stable reference until that view changes). */
export const useActiveView = (): RunView =>
  useRunStore((s) => (s.activeThreadId ? (s.views[s.activeThreadId] ?? EMPTY_VIEW) : EMPTY_VIEW));
