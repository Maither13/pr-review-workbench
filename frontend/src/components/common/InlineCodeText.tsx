import { Fragment } from "react";

const INLINE_CODE_RE = /`([^`\n]+)`/g;

/** Safely renders markdown-style `inline code` spans without raw HTML injection. */
export function InlineCodeText({ text }: { text: string }) {
  if (!text || !text.includes("`")) return <>{text}</>;

  const parts: { code: boolean; value: string }[] = [];
  let lastIndex = 0;
  for (const match of text.matchAll(INLINE_CODE_RE)) {
    const idx = match.index ?? 0;
    if (idx > lastIndex) parts.push({ code: false, value: text.slice(lastIndex, idx) });
    parts.push({ code: true, value: match[1] });
    lastIndex = idx + match[0].length;
  }
  if (lastIndex < text.length) parts.push({ code: false, value: text.slice(lastIndex) });

  return (
    <>
      {parts.map((part, idx) =>
        part.code ? (
          <code
            key={idx}
            className="mx-0.5 rounded bg-white/[0.08] px-1 py-0.5 font-mono text-[0.92em] text-zinc-100"
          >
            {part.value}
          </code>
        ) : (
          <Fragment key={idx}>{part.value}</Fragment>
        )
      )}
    </>
  );
}
