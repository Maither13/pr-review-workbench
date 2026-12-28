import { useMemo, useState } from "react";
import { WrapText } from "lucide-react";
import { InlineCodeText } from "./InlineCodeText";

type RowKind = "file" | "hunk" | "add" | "del" | "ctx" | "meta";

interface DiffRow {
  key: number;
  kind: RowKind;
  text: string;
  oldNo?: number;
  newNo?: number;
  adds?: number;
  dels?: number;
}

const MAX_ROWS = 4000;
const HUNK_RE = /^@@\s+-(\d+)(?:,\d+)?\s+\+(\d+)(?:,\d+)?\s+@@/;

export function parseUnifiedDiff(text: string): DiffRow[] {
  const rows: DiffRow[] = [];
  const lines = text.replace(/\r\n/g, "\n").split("\n");
  let oldNo = 0;
  let newNo = 0;
  let inHunk = false;
  let currentFile: DiffRow | null = null;

  for (let idx = 0; idx < lines.length; idx += 1) {
    const line = lines[idx];
    if (idx === lines.length - 1 && line === "") break;
    if (line.startsWith("diff --git ") || line.startsWith("--- ") || line.startsWith("index ")) continue;

    if (line.startsWith("+++ ")) {
      const path = line.slice(4).split("\t")[0].trim().replace(/^b\//, "");
      currentFile = { key: idx, kind: "file", text: path, adds: 0, dels: 0 };
      rows.push(currentFile);
      inHunk = false;
      continue;
    }

    const hunk = HUNK_RE.exec(line);
    if (hunk) {
      oldNo = Number(hunk[1]);
      newNo = Number(hunk[2]);
      inHunk = true;
      rows.push({ key: idx, kind: "hunk", text: line });
      continue;
    }

    if (!inHunk) {
      rows.push({ key: idx, kind: "meta", text: line });
      continue;
    }

    if (line.startsWith("+")) {
      rows.push({ key: idx, kind: "add", text: line.slice(1), newNo });
      newNo += 1;
      if (currentFile) currentFile.adds = (currentFile.adds ?? 0) + 1;
    } else if (line.startsWith("-")) {
      rows.push({ key: idx, kind: "del", text: line.slice(1), oldNo });
      oldNo += 1;
      if (currentFile) currentFile.dels = (currentFile.dels ?? 0) + 1;
    } else if (line.startsWith("\\")) {
      rows.push({ key: idx, kind: "meta", text: line });
    } else {
      rows.push({ key: idx, kind: "ctx", text: line.startsWith(" ") ? line.slice(1) : line, oldNo, newNo });
      oldNo += 1;
      newNo += 1;
    }
  }
  return rows;
}

const ROW_TONE: Record<"add" | "del" | "ctx", string> = {
  add: "bg-emerald-500/10 text-emerald-200",
  del: "bg-rose-500/10 text-rose-200",
  ctx: "text-zinc-300",
};

const ROW_SIGN: Record<"add" | "del" | "ctx", string> = { add: "+", del: "-", ctx: " " };

export function DiffViewer({
  diff,
  emptyText,
  summary,
}: {
  diff: string;
  emptyText: string;
  summary?: string;
}) {
  const rows = useMemo(() => parseUnifiedDiff(diff), [diff]);
  const [softWrap, setSoftWrap] = useState(false);

  if (!diff.trim()) {
    return (
      <div className="flex min-h-48 items-center justify-center rounded-xl border border-dashed border-white/[0.08] px-4 text-center text-xs text-zinc-400">
        {emptyText}
      </div>
    );
  }

  const visible = rows.slice(0, MAX_ROWS);

  return (
    <div className="overflow-hidden rounded-xl border border-white/[0.07] bg-[var(--wb-code)] font-mono text-xs leading-6">
      <div className="flex items-center justify-between gap-3 border-b border-white/[0.06] bg-white/[0.02] px-4 py-1.5 font-sans text-[11px] text-zinc-400">
        <span className="min-w-0 truncate">
          {summary ? <InlineCodeText text={summary} /> : "Unified Diff"}
        </span>
        <button
          type="button"
          aria-pressed={softWrap}
          onClick={() => setSoftWrap((v) => !v)}
          title={softWrap ? "切换为横向滚动" : "切换为自动换行"}
          className={`flex shrink-0 items-center gap-1 rounded-md px-2 py-0.5 transition-colors ${
            softWrap ? "bg-white/[0.1] text-zinc-100" : "text-zinc-400 hover:bg-white/[0.06] hover:text-zinc-200"
          }`}
        >
          <WrapText className="h-3 w-3" />
          自动换行
        </button>
      </div>
      <div className={softWrap ? "overflow-x-hidden" : "overflow-x-auto"}>
        {visible.map((row) => {
          if (row.kind === "file") {
            return (
              <div
                key={row.key}
                className="flex items-center justify-between border-y border-white/[0.06] bg-white/[0.03] px-4 py-2 text-zinc-200 first:border-t-0"
              >
                <span className="font-medium">{row.text}</span>
                <span className="text-[11px]">
                  <span className="text-emerald-400">+{row.adds ?? 0}</span>{" "}
                  <span className="text-rose-400">-{row.dels ?? 0}</span>
                </span>
              </div>
            );
          }
          if (row.kind === "hunk") {
            return (
              <div
                key={row.key}
                className={`${softWrap ? "whitespace-pre-wrap break-words" : "whitespace-pre"} bg-white/[0.02] px-4 py-0.5 text-[11px] text-zinc-400`}
              >
                {row.text}
              </div>
            );
          }
          if (row.kind === "meta") {
            return (
              <div
                key={row.key}
                className={`${softWrap ? "whitespace-pre-wrap break-words" : "whitespace-pre"} px-3 italic text-zinc-400`}
              >
                {row.text || " "}
              </div>
            );
          }
          return (
            <div key={row.key} className={`flex ${softWrap ? "min-w-0" : "min-w-max"} ${ROW_TONE[row.kind]}`}>
              <span className="w-10 shrink-0 select-none pr-2 text-right text-[11px] text-zinc-500">
                {row.oldNo ?? ""}
              </span>
              <span className="w-10 shrink-0 select-none pr-2 text-right text-[11px] text-zinc-500">
                {row.newNo ?? ""}
              </span>
              <span className="w-4 shrink-0 select-none text-center opacity-75">{ROW_SIGN[row.kind]}</span>
              <span className={`${softWrap ? "min-w-0 flex-1 whitespace-pre-wrap break-all" : "whitespace-pre"} pr-6`}>
                {row.text || " "}
              </span>
            </div>
          );
        })}
      </div>
      {rows.length > MAX_ROWS && (
        <div className="border-t border-[#2a2a2a] px-3 py-2 font-sans text-[11px] text-zinc-400">
          Diff 过长，仅渲染前 {MAX_ROWS} 行（共 {rows.length} 行）
        </div>
      )}
    </div>
  );
}
