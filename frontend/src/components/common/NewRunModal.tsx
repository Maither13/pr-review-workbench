import { useEffect } from "react";
import { X } from "lucide-react";
import { useRunStore } from "../../stores/useRunStore";
import { NewRunForm } from "./NewRunForm";

export function NewRunModal() {
  const open = useRunStore((s) => s.newRunOpen);
  const setNewRunOpen = useRunStore((s) => s.setNewRunOpen);
  const mode = useRunStore((s) => s.mode);

  useEffect(() => {
    if (!open) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") setNewRunOpen(false);
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [open, setNewRunOpen]);

  if (!open) return null;

  return (
    <div
      className="fixed inset-0 z-50 flex items-center justify-center bg-black/60 p-6"
      onClick={() => setNewRunOpen(false)}
    >
      <div
        role="dialog"
        aria-modal="true"
        aria-label="新建 PR 审查"
        className="w-full max-w-[440px] rounded-2xl border border-white/[0.09] bg-[#19191d] p-5 shadow-[0_24px_64px_rgba(0,0,0,0.6)]"
        onClick={(e) => e.stopPropagation()}
      >
        <div className="mb-4 flex items-start justify-between gap-3">
          <div>
            <h2 className="text-[15px] font-medium text-zinc-100">新建 PR 审查</h2>
            <p className="mt-0.5 text-xs text-zinc-500">
              {mode === "mock" ? "使用浏览器内演示数据模拟完整流程" : "连接到实时后端执行审查"}
            </p>
          </div>
          <button
            type="button"
            aria-label="关闭"
            onClick={() => setNewRunOpen(false)}
            className="rounded-lg p-1.5 text-zinc-500 transition-colors hover:bg-white/[0.06] hover:text-zinc-200"
          >
            <X className="h-4 w-4" />
          </button>
        </div>

        <NewRunForm variant="dialog" onSubmitted={() => setNewRunOpen(false)} />
      </div>
    </div>
  );
}
