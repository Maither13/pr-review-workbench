import { useEffect } from "react";
import { X } from "lucide-react";
import { useRunStore } from "../../stores/useRunStore";

const NOTICE_TTL_MS = 4000;

export function Toasts() {
  const errorMessage = useRunStore((s) => s.errorMessage);
  const notice = useRunStore((s) => s.notice);
  const dismissError = useRunStore((s) => s.dismissError);
  const dismissNotice = useRunStore((s) => s.dismissNotice);

  useEffect(() => {
    if (!notice) return;
    const t = window.setTimeout(dismissNotice, NOTICE_TTL_MS);
    return () => window.clearTimeout(t);
  }, [notice, dismissNotice]);

  if (!errorMessage && !notice) return null;

  return (
    <div className="pointer-events-none fixed bottom-5 left-1/2 z-40 flex w-[min(480px,90vw)] -translate-x-1/2 flex-col gap-2">
      {errorMessage && (
        <div
          role="alert"
          className="pointer-events-auto flex items-start gap-3 rounded-xl border border-white/[0.09] border-l-2 border-l-rose-400 bg-[#1c1c21]/95 px-3.5 py-2.5 text-xs text-zinc-100 shadow-[0_12px_32px_rgba(0,0,0,0.5)]"
        >
          <span className="flex-1 break-words text-rose-200">{errorMessage}</span>
          <button
            type="button"
            aria-label="关闭错误提示"
            onClick={dismissError}
            className="-m-1 shrink-0 p-1 text-zinc-500 transition-colors hover:text-zinc-200"
          >
            <X className="h-3.5 w-3.5" />
          </button>
        </div>
      )}
      {notice && (
        <div
          role="status"
          className="pointer-events-auto flex items-start gap-3 rounded-xl border border-white/[0.09] border-l-2 border-l-zinc-400 bg-[#1c1c21]/95 px-3.5 py-2.5 text-xs text-zinc-200 shadow-[0_12px_32px_rgba(0,0,0,0.5)]"
        >
          <span className="flex-1 break-words">{notice}</span>
          <button
            type="button"
            aria-label="关闭提示"
            onClick={dismissNotice}
            className="-m-1 shrink-0 p-1 text-zinc-500 transition-colors hover:text-zinc-200"
          >
            <X className="h-3.5 w-3.5" />
          </button>
        </div>
      )}
    </div>
  );
}
