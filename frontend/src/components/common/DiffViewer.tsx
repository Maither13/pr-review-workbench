import { useMemo, useState } from "react";
import { Columns2, Rows3, WrapText } from "lucide-react";
import { InlineCodeText } from "./InlineCodeText";
import { useHighlightedLines, type HighlightedLine } from "./highlighter";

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
}

export interface SplitDiffPair {
  key: string;
  kind: "file" | "hunk" | "meta" | "pair";
  headerRow?: DiffRow;
  left?: DiffRow;
  right?: DiffRow;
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
      rows.push({ key: idx, kind: "add", text: line.slice(1), newNo, codeIdx });
      codeIdx += 1;
      newNo += 1;
      if (currentFile) currentFile.adds = (currentFile.adds ?? 0) + 1;
    } else if (line.startsWith("-")) {
      rows.push({ key: idx, kind: "del", text: line.slice(1), oldNo, codeIdx });
      codeIdx += 1;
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
      });
      codeIdx += 1;
      oldNo += 1;
      newNo += 1;
    }
  }
  return rows;
}

export function buildSplitPairs(rows: DiffRow[]): SplitDiffPair[] {
  const out: SplitDiffPair[] = [];
  let i = 0;
  while (i < rows.length) {
    const row = rows[i];
    if (row.kind === "file" || row.kind === "hunk" || row.kind === "meta") {
      out.push({ key: `hdr-${row.key}`, kind: row.kind, headerRow: row });
      i += 1;
      continue;
    }
    if (row.kind === "ctx") {
      out.push({ key: `ctx-${row.key}`, kind: "pair", left: row, right: row });
      i += 1;
      continue;
    }

    const dels: DiffRow[] = [];
    const adds: DiffRow[] = [];
    while (i < rows.length && (rows[i].kind === "del" || rows[i].kind === "add")) {
      if (rows[i].kind === "del") dels.push(rows[i]);
      else adds.push(rows[i]);
      i += 1;
    }
    const maxLen = Math.max(dels.length, adds.length);
    for (let k = 0; k < maxLen; k += 1) {
      out.push({
        key: `pair-${dels[k]?.key ?? "x"}-${adds[k]?.key ?? "y"}-${k}`,
        kind: "pair",
        left: dels[k],
        right: adds[k],
      });
    }
  }
  return out;
}

const ROW_TONE: Record<"add" | "del" | "ctx", string> = {
  add: "bg-emerald-500/10 text-emerald-100",
  del: "bg-rose-500/10 text-rose-100",
  ctx: "text-zinc-300",
};

const ROW_SIGN: Record<"add" | "del" | "ctx", string> = { add: "+", del: "-", ctx: " " };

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
  const [softWrap, setSoftWrap] = useState(false);
  const [viewMode, setViewMode] = useState<"unified" | "split">("unified");

  const visible = useMemo(() => rows.slice(0, MAX_ROWS), [rows]);
  const firstFilePath = useMemo(() => visible.find((r) => r.kind === "file")?.text ?? "code.py", [visible]);
  const codeBlock = useMemo(
    () => visible.filter((r) => r.codeIdx !== undefined).map((r) => r.text).join("\n"),
    [visible]
  );
  const highlightedLines = useHighlightedLines(codeBlock, firstFilePath);
  const splitPairs = useMemo(
    () => (viewMode === "split" ? buildSplitPairs(visible) : []),
    [viewMode, visible]
  );

  if (!diff.trim()) {
    return (
      <div className="flex min-h-48 items-center justify-center rounded-xl border border-dashed border-white/[0.08] px-4 text-center text-xs text-zinc-400">
        {emptyText}
      </div>
    );
  }

  return (
    <div className="overflow-hidden rounded-xl border border-white/[0.07] bg-[var(--wb-code)] font-mono text-xs leading-6">
      <div className="flex items-center justify-between gap-3 border-b border-white/[0.06] bg-white/[0.02] px-4 py-1.5 font-sans text-[11px] text-zinc-400">
        <span className="min-w-0 truncate">
          {summary ? <InlineCodeText text={summary} /> : "Unified Diff"}
        </span>
        <div className="flex shrink-0 items-center gap-1.5">
          <div className="flex items-center rounded-md bg-white/[0.04] p-0.5">
            <button
              type="button"
              aria-pressed={viewMode === "unified"}
              onClick={() => setViewMode("unified")}
              className={`flex items-center gap-1 rounded px-2 py-0.5 transition-colors ${
                viewMode === "unified" ? "bg-white/[0.12] text-zinc-100" : "text-zinc-400 hover:text-zinc-200"
              }`}
            >
              <Rows3 className="h-3 w-3" />
              单栏
            </button>
            <button
              type="button"
              aria-pressed={viewMode === "split"}
              onClick={() => setViewMode("split")}
              className={`flex items-center gap-1 rounded px-2 py-0.5 transition-colors ${
                viewMode === "split" ? "bg-white/[0.12] text-zinc-100" : "text-zinc-400 hover:text-zinc-200"
              }`}
            >
              <Columns2 className="h-3 w-3" />
              双栏
            </button>
          </div>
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
      </div>

      {viewMode === "unified" ? (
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
            const tokens = row.codeIdx !== undefined ? highlightedLines?.[row.codeIdx] : undefined;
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
                  {renderCodeTokens(row.text, tokens)}
                </span>
              </div>
            );
          })}
        </div>
      ) : (
        <div className="overflow-x-auto">
          {splitPairs.map((pair) => {
            if (pair.kind === "file" && pair.headerRow) {
              const r = pair.headerRow;
              return (
                <div
                  key={pair.key}
                  className="flex items-center justify-between border-y border-white/[0.06] bg-white/[0.03] px-4 py-2 text-zinc-200 first:border-t-0"
                >
                  <span className="font-medium">{r.text}</span>
                  <span className="text-[11px]">
                    <span className="text-emerald-400">+{r.adds ?? 0}</span>{" "}
                    <span className="text-rose-400">-{r.dels ?? 0}</span>
                  </span>
                </div>
              );
            }
            if (pair.kind === "hunk" && pair.headerRow) {
              return (
                <div key={pair.key} className="bg-white/[0.02] px-4 py-0.5 text-[11px] text-zinc-400">
                  {pair.headerRow.text}
                </div>
              );
            }
            if (pair.kind === "meta" && pair.headerRow) {
              return (
                <div key={pair.key} className="px-3 italic text-zinc-400">
                  {pair.headerRow.text || " "}
                </div>
              );
            }
            const l = pair.left;
            const r = pair.right;
            const lTok = l?.codeIdx !== undefined ? highlightedLines?.[l.codeIdx] : undefined;
            const rTok = r?.codeIdx !== undefined ? highlightedLines?.[r.codeIdx] : undefined;
            const cellWrap = softWrap ? "whitespace-pre-wrap break-all" : "whitespace-pre";
            return (
              <div key={pair.key} className="grid min-w-[640px] grid-cols-2 divide-x divide-white/[0.06]">
                <div
                  className={`flex min-w-0 overflow-hidden ${
                    l?.kind === "del" ? "bg-rose-500/10 text-rose-100" : l ? "text-zinc-300" : "bg-white/[0.015]"
                  }`}
                >
                  <span className="w-9 shrink-0 select-none pr-2 text-right text-[11px] text-zinc-500">
                    {l?.oldNo ?? ""}
                  </span>
                  <span className="w-4 shrink-0 select-none text-center opacity-75">
                    {l?.kind === "del" ? "-" : " "}
                  </span>
                  <span className={`min-w-0 flex-1 pr-3 ${cellWrap}`}>
                    {l ? renderCodeTokens(l.text, lTok) : " "}
                  </span>
                </div>
                <div
                  className={`flex min-w-0 overflow-hidden ${
                    r?.kind === "add" ? "bg-emerald-500/10 text-emerald-100" : r ? "text-zinc-300" : "bg-white/[0.015]"
                  }`}
                >
                  <span className="w-9 shrink-0 select-none pr-2 text-right text-[11px] text-zinc-500">
                    {r?.newNo ?? ""}
                  </span>
                  <span className="w-4 shrink-0 select-none text-center opacity-75">
                    {r?.kind === "add" ? "+" : " "}
                  </span>
                  <span className={`min-w-0 flex-1 pr-3 ${cellWrap}`}>
                    {r ? renderCodeTokens(r.text, rTok) : " "}
                  </span>
                </div>
              </div>
            );
          })}
        </div>
      )}

      {rows.length > MAX_ROWS && (
        <div className="border-t border-[#2a2a2a] px-3 py-2 font-sans text-[11px] text-zinc-400">
          Diff 过长，仅渲染前 {MAX_ROWS} 行（共 {rows.length} 行）
        </div>
      )}
    </div>
  );
}
