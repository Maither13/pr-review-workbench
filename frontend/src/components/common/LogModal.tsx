import { useEffect } from "react";
import { Copy, Loader2, X } from "lucide-react";
import { useRunStore } from "../../stores/useRunStore";

export function LogModal() {
  const logModal = useRunStore((s) => s.logModal);
  const closeLogModal = useRunStore((s) => s.closeLogModal);

  useEffect(() => {
    if (!logModal.open) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") closeLogModal();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [logModal.open, closeLogModal]);

  if (!logModal.open) return null;
  const { data, loading, error, execId } = logModal;

  return (
    <div
      className="fixed inset-0 z-50 flex items-center justify-center bg-black/65 p-6"
      onClick={closeLogModal}
    >
      <div
        role="dialog"
        aria-modal="true"
        aria-label="完整沙箱日志"
        className="flex max-h-full w-full max-w-5xl flex-col overflow-hidden rounded-2xl border border-white/[0.09] bg-[var(--wb-drawer)] shadow-[0_24px_64px_rgba(0,0,0,0.65)]"
        onClick={(e) => e.stopPropagation()}
      >
        <div className="flex shrink-0 items-center justify-between gap-3 border-b border-white/[0.07] px-5 py-3 text-xs">
          <div className="flex min-w-0 flex-wrap items-center gap-3">
            <span className="font-medium text-zinc-100">完整日志</span>
            <span className="font-mono text-[11px] text-zinc-500">{execId}</span>
            {data && (
              <>
                <span className={data.exit_code === 0 ? "text-emerald-300" : "text-rose-300"}>
                  {data.exit_code === 0 ? "通过" : "失败"}
                  <span className="ml-1 font-mono text-[11px] text-zinc-600">exit {data.exit_code}</span>
                </span>
                <span className="text-[11px] text-zinc-500">{(data.duration_ms / 1000).toFixed(1)} s</span>
                <span className="font-mono text-[11px] text-zinc-600">{data.container_id}</span>
                <span
                  className={`text-[11px] ${data.from_archive ? "text-zinc-400" : "text-amber-300"}`}
                  title={data.from_archive ? "来自服务端全量归档" : "归档不可用，仅显示裁剪后的摘要"}
                >
                  {data.from_archive ? "已归档" : "摘要（已截断）"}
                </span>
              </>
            )}
          </div>
          <div className="flex shrink-0 items-center gap-1">
            {data && (
              <button
                type="button"
                aria-label="复制日志"
                title="复制日志"
                onClick={() => void navigator.clipboard?.writeText(data.full_log)}
                className="rounded p-1.5 text-zinc-400 transition-colors hover:bg-[#232323] hover:text-zinc-200"
              >
                <Copy className="h-3.5 w-3.5" />
              </button>
            )}
            <button
              type="button"
              aria-label="关闭"
              title="关闭 (Esc)"
              onClick={closeLogModal}
              className="rounded p-1.5 text-zinc-400 transition-colors hover:bg-[#232323] hover:text-zinc-200"
            >
              <X className="h-4 w-4" />
            </button>
          </div>
        </div>

        <div className="min-h-[200px] flex-1 overflow-auto bg-[var(--wb-code)] p-5">
          {loading ? (
            <div className="flex items-center gap-2 text-xs text-zinc-400">
              <Loader2 className="h-3.5 w-3.5 animate-spin" /> 读取归档日志...
            </div>
          ) : error ? (
            <div className="text-xs text-rose-300">{error}</div>
          ) : (
            <pre className="whitespace-pre-wrap break-words font-mono text-[11px] leading-5 text-zinc-300">
              {data?.full_log || "（空日志）"}
            </pre>
          )}
        </div>
      </div>
    </div>
  );
}
