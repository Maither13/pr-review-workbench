import { useEffect, useId, useRef } from "react";
import { X } from "lucide-react";
import { useRunStore } from "../../stores/useRunStore";
import { NewRunForm } from "./NewRunForm";

export function NewRunModal() {
  const open = useRunStore((s) => s.newRunOpen);
  const setNewRunOpen = useRunStore((s) => s.setNewRunOpen);
  const mode = useRunStore((s) => s.mode);
  const dialogRef = useRef<HTMLDialogElement | null>(null);
  const titleId = useId();

  useEffect(() => {
    const dialog = dialogRef.current;
    if (!dialog) return;
    if (open) {
      if (!dialog.open) dialog.showModal();
    } else if (dialog.open) {
      dialog.close();
    }
  }, [open]);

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
    setNewRunOpen(false);
  };

  return (
    <dialog
      ref={dialogRef}
      {...({ closedby: "any" } as Record<string, string>)}
      aria-labelledby={titleId}
      onClose={handleClose}
      className="wb-dialog"
    >
      <div className="rounded-2xl border border-white/[0.09] bg-[#19191d] p-5 shadow-[0_24px_64px_rgba(0,0,0,0.6)]">
        <div className="mb-4 flex items-start justify-between gap-3">
          <div>
            <h2 id={titleId} className="text-[15px] font-medium text-zinc-100">
              新建 PR 审查
            </h2>
            <p className="mt-0.5 text-xs text-zinc-400">
              {mode === "mock" ? "使用浏览器内演示数据模拟完整流程" : "连接到实时后端执行审查"}
            </p>
          </div>
          <button
            type="button"
            aria-label="关闭"
            onClick={handleClose}
            className="rounded-lg p-1.5 text-zinc-400 transition-colors hover:bg-white/[0.06] hover:text-zinc-200"
          >
            <X className="h-4 w-4" />
          </button>
        </div>

        <NewRunForm variant="dialog" onSubmitted={handleClose} />
      </div>
    </dialog>
  );
}
