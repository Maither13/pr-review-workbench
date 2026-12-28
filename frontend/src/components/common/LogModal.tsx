import { useEffect, useId, useRef } from "react";
import { Copy, Loader2, X } from "lucide-react";
import { useRunStore } from "../../stores/useRunStore";

export function LogModal() {
  const logModal = useRunStore((s) => s.logModal);
  const closeLogModal = useRunStore((s) => s.closeLogModal);
  const dialogRef = useRef<HTMLDialogElement | null>(null);
  const titleId = useId();

  useEffect(() => {
    const dialog = dialogRef.current;
    if (!dialog) return;
    if (logModal.open) {
      if (!dialog.open) dialog.showModal();
    } else if (dialog.open) {
      dialog.close();
    }
  }, [logModal.open]);

  useEffect(() => {
    const dialog = dialogRef.current;
    if (!dialog || "closedBy" in HTMLDialogElement.prototype) return;

    const isOutside = (e: PointerEvent) => {
      const r = dialog.getBoundingClientRect();
      return e.clientX < r.left || e.clientX > r.right || e.clientY < r.top || e.clientY > r.bottom;
    };
    let pressedOutside = false;
    const onDown = (e: PointerEvent) => {
      pressedOutside = isOutside(e);
    };
    const onUp = (e: PointerEvent) => {
      if (pressedOutside && isOutside(e)) dialog.close();
    };
    dialog.addEventListener("pointerdown", onDown);
    dialog.addEventListener("pointerup", onUp);
    return () => {
      dialog.removeEventListener("pointerdown", onDown);
      dialog.removeEventListener("pointerup", onUp);
    };
  }, []);

  const handleClose = () => {
    const dialog = dialogRef.current;
    if (dialog) dialog.returnValue = "";
    closeLogModal();
  };

  const { data, loading, error, execId } = logModal;

  return (
    <dialog
      ref={dialogRef}
      {...({ closedby: "any" } as Record<string, string>)}
      aria-labelledby={titleId}
      onClose={handleClose}
      className="wb-dialog wb-dialog-wide"
    >
      <div className="flex max-h-[82vh] w-full flex-col overflow-hidden rounded-2xl border border-white/[0.09] bg-[var(--wb-drawer)] shadow-[0_24px_64px_rgba(0,0,0,0.65)]">
        <div className="flex shrink-0 items-center justify-between gap-3 border-b border-white/[0.07] px-5 py-3 text-xs">
          <div className="flex min-w-0 flex-wrap items-center gap-3">
            <span id={titleId} className="font-medium text-zinc-100">
              完整日志
            </span>
            <span className="font-mono text-[11px] text-zinc-400">{execId}</span>
            {data && (
              <>
                <span className={data.exit_code === 0 ? "text-emerald-300" : "text-rose-300"}>
                  {data.exit_code === 0 ? "通过" : "失败"}
                  <span className="ml-1 font-mono text-[11px] text-zinc-400">exit {data.exit_code}</span>
                </span>
                <span className="text-[11px] text-zinc-400">{(data.duration_ms / 1000).toFixed(1)} s</span>
                <span className="font-mono text-[11px] text-zinc-400">{data.container_id}</span>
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
              onClick={handleClose}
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
    </dialog>
  );
}
