import { useMemo, useState } from "react";
import { WrapText } from "lucide-react";
import { InlineCodeText } from "./InlineCodeText";
import { useHighlightedFiles, type HighlightBlock, type HighlightedLine } from "./highlighter";

type RowKind = "file" | "hunk" | "add" | "del" | "ctx" | "meta";

export interface DiffRow {
  key: number;
  kind: RowKind;
  text: string;
  oldNo?: number;
  newNo?: number;
  adds?: number;
  dels?: number;
  codeIdx?: number;
  sectionId?: string;
  filePath?: string;
  sectionCodeIdx?: number;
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
  let codeIdx = 0;
  let sectionSeq = 0;
  let currentSectionId = "sec-0";
  let currentFilePath = "code.py";
  let sectionCodeIdx = 0;

  for (let idx = 0; idx < lines.length; idx += 1) {
    const line = lines[idx];
    if (idx === lines.length - 1 && line === "") break;
    if (line.startsWith("diff --git ") || line.startsWith("--- ") || line.startsWith("index ")) continue;

    if (line.startsWith("+++ ")) {
      const path = line.slice(4).split("\t")[0].trim().replace(/^b\//, "");
      sectionSeq += 1;
      currentSectionId = `sec-${sectionSeq}`;
      currentFilePath = path || "code.py";
      sectionCodeIdx = 0;
      currentFile = {
        key: idx,
        kind: "file",
        text: path,
        adds: 0,
        dels: 0,
        sectionId: currentSectionId,
        filePath: currentFilePath,
      };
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
      rows.push({
        key: idx,
        kind: "add",
        text: line.slice(1),
        newNo,
        codeIdx,
        sectionId: currentSectionId,
        filePath: currentFilePath,
        sectionCodeIdx,
      });
      codeIdx += 1;
      sectionCodeIdx += 1;
      newNo += 1;
      if (currentFile) currentFile.adds = (currentFile.adds ?? 0) + 1;
    } else if (line.startsWith("-")) {
      rows.push({
        key: idx,
        kind: "del",
        text: line.slice(1),
        oldNo,
        codeIdx,
        sectionId: currentSectionId,
        filePath: currentFilePath,
        sectionCodeIdx,
      });
      codeIdx += 1;
      sectionCodeIdx += 1;
      oldNo += 1;
      if (currentFile) currentFile.dels = (currentFile.dels ?? 0) + 1;
    } else if (line.startsWith("\\")) {
      rows.push({ key: idx, kind: "meta", text: line });
    } else {
      rows.push({
        key: idx,
        kind: "ctx",
        text: line.startsWith(" ") ? line.slice(1) : line,
        oldNo,
        newNo,
        codeIdx,
        sectionId: currentSectionId,
        filePath: currentFilePath,
        sectionCodeIdx,
      });
      codeIdx += 1;
      sectionCodeIdx += 1;
      oldNo += 1;
      newNo += 1;
    }
  }
  return rows;
}

const ROW_TONE: Record<"add" | "del" | "ctx", string> = {
  add: "bg-emerald-500/[0.11] text-emerald-100",
  del: "bg-rose-500/[0.11] text-rose-100",
  ctx: "text-zinc-200",
};

const ROW_SIGN: Record<"add" | "del" | "ctx", string> = { add: "+", del: "-", ctx: " " };

const ROW_SIGN_TONE: Record<"add" | "del" | "ctx", string> = {
  add: "text-emerald-400",
  del: "text-rose-400",
  ctx: "text-zinc-600",
};

function renderCodeTokens(text: string, tokens?: HighlightedLine) {
  if (!tokens || tokens.length === 0) return text || " ";
  return tokens.map((tok, idx) => (
    <span key={idx} style={tok.color ? { color: tok.color } : undefined}>
      {tok.content}
    </span>
  ));
}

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
  const [softWrap, setSoftWrap] = useState(true);

  const visible = useMemo(() => rows.slice(0, MAX_ROWS), [rows]);
  const highlightBlocks = useMemo<HighlightBlock[]>(() => {
    const grouped = new Map<string, { path: string; lines: string[] }>();
    for (const row of visible) {
      if (!row.sectionId || row.sectionCodeIdx === undefined) continue;
      let entry = grouped.get(row.sectionId);
      if (!entry) {
        entry = { path: row.filePath ?? "code.py", lines: [] };
        grouped.set(row.sectionId, entry);
      }
      entry.lines.push(row.text);
    }
    return Array.from(grouped.entries()).map(([id, entry]) => ({
      id,
      path: entry.path,
      code: entry.lines.join("\n"),
    }));
  }, [visible]);
  const highlightedBySection = useHighlightedFiles(highlightBlocks);

  const getRowTokens = (row?: DiffRow): HighlightedLine | undefined =>
    row?.sectionId && row.sectionCodeIdx !== undefined
      ? highlightedBySection.get(row.sectionId)?.[row.sectionCodeIdx]
      : undefined;

  if (!diff.trim()) {
    return (
      <div className="flex min-h-48 items-center justify-center rounded-xl border border-dashed border-white/[0.08] px-4 text-center text-xs text-zinc-400">
        {emptyText}
      </div>
    );
  }

  return (
    <div className="overflow-hidden rounded-xl border border-white/[0.07] bg-[var(--wb-code)] font-mono text-[13px] leading-6">
      <div className="flex items-center justify-between gap-3 border-b border-white/[0.06] bg-white/[0.02] px-4 py-1.5 font-sans text-xs text-zinc-400">
        <span className="min-w-0 truncate">
          {summary ? <InlineCodeText text={summary} /> : "Unified Diff"}
        </span>
        <button
          type="button"
          aria-pressed={softWrap}
          onClick={() => setSoftWrap((v) => !v)}
          title={softWrap ? "点击关闭自动换行（横向滚动）" : "点击开启自动换行"}
          className={`flex shrink-0 items-center gap-1 rounded-md px-2 py-0.5 transition-colors ${
            softWrap ? "bg-white/[0.09] text-zinc-200" : "text-zinc-500 hover:bg-white/[0.06] hover:text-zinc-200"
          }`}
        >
          <WrapText className="h-3.5 w-3.5" />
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
                <span className="truncate font-medium">{row.text}</span>
                <span className="shrink-0 text-xs">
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
                className={`${softWrap ? "whitespace-pre-wrap break-words [overflow-wrap:anywhere]" : "whitespace-pre"} bg-white/[0.02] px-4 py-0.5 text-xs text-zinc-400`}
              >
                {row.text}
              </div>
            );
          }
          if (row.kind === "meta") {
            return (
              <div
                key={row.key}
                className={`${softWrap ? "whitespace-pre-wrap break-words [overflow-wrap:anywhere]" : "whitespace-pre"} px-3 italic text-zinc-400`}
              >
                {row.text || " "}
              </div>
            );
          }
          const tokens = getRowTokens(row);
          return (
            <div key={row.key} className={`flex ${softWrap ? "min-w-0" : "min-w-max"} ${ROW_TONE[row.kind]}`}>
              <span className="w-9 shrink-0 select-none pr-1.5 text-right text-xs text-zinc-500">
                {row.oldNo ?? ""}
              </span>
              <span className="w-9 shrink-0 select-none pr-2 text-right text-xs text-zinc-500">
                {row.newNo ?? ""}
              </span>
              <span className={`w-4 shrink-0 select-none text-center ${ROW_SIGN_TONE[row.kind]}`}>
                {ROW_SIGN[row.kind]}
              </span>
              <span
                className={`${
                  softWrap
                    ? "min-w-0 flex-1 whitespace-pre-wrap break-words [overflow-wrap:anywhere]"
                    : "whitespace-pre"
                } pr-3`}
              >
                {renderCodeTokens(row.text, tokens)}
              </span>
            </div>
          );
        })}
      </div>

      {rows.length > MAX_ROWS && (
        <div className="border-t border-[#2a2a2a] px-3 py-2 font-sans text-xs text-zinc-400">
          Diff 过长，仅渲染前 {MAX_ROWS} 行（共 {rows.length} 行）
        </div>
      )}
    </div>
  );
}
