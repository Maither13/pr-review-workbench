import { useEffect, useRef, useState } from "react";
import type { TerminalLine } from "../../api/types";

const LEVEL_TONE: Record<TerminalLine["level"], string> = {
  info: "text-zinc-300",
  warn: "text-amber-300",
  error: "text-rose-400",
};

export function TerminalView({ lines }: { lines: TerminalLine[] }) {
  const containerRef = useRef<HTMLDivElement | null>(null);
  const endRef = useRef<HTMLDivElement | null>(null);
  const [stickToBottom, setStickToBottom] = useState(true);

  useEffect(() => {
    if (stickToBottom) endRef.current?.scrollIntoView({ block: "end" });
  }, [lines, stickToBottom]);

  const onScroll = () => {
    const el = containerRef.current;
    if (!el) return;
    setStickToBottom(el.scrollHeight - el.scrollTop - el.clientHeight < 40);
  };

  return (
    <div
      ref={containerRef}
      onScroll={onScroll}
      className="wb-scroll h-full overflow-y-auto bg-[var(--wb-code)] px-6 py-4 font-mono text-[13px] leading-6"
    >
      {lines.length === 0 ? (
        <div className="text-xs text-zinc-500">等待沙箱执行…</div>
      ) : (
        lines.map((item, idx) => {
          const showDivider = idx === 0 || lines[idx - 1].retry !== item.retry;
          return (
            <div key={item.id}>
              {showDivider && (
                <div className="my-2 flex items-center gap-2 text-xs text-zinc-500">
                  <span className="h-px flex-1 bg-white/[0.06]" />
                  <span>{item.retry === 0 ? "基线执行" : `第 ${item.retry} 轮补丁回归`}</span>
                  <span className="h-px flex-1 bg-white/[0.06]" />
                </div>
              )}
              <div className={`flex gap-2.5 ${LEVEL_TONE[item.level]}`}>
                <span className="shrink-0 select-none text-xs text-zinc-500">{item.timestamp}</span>
                <span className="whitespace-pre-wrap break-all">{item.line || " "}</span>
              </div>
            </div>
          );
        })
      )}
      <div ref={endRef} />
      {!stickToBottom && lines.length > 0 && (
        <button
          type="button"
          onClick={() => setStickToBottom(true)}
          className="sticky bottom-2 left-full ml-auto block rounded-lg border border-white/[0.1] bg-[var(--wb-elevated)] px-2.5 py-1 font-sans text-xs text-zinc-200 transition-[background-color,transform] hover:bg-white/[0.12] active:scale-[0.96]"
        >
          跳到最新 ↓
        </button>
      )}
    </div>
  );
}
