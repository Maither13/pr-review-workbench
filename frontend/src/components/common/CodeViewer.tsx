import { useEffect, useMemo, useRef } from "react";
import { observeElementRect, useVirtualizer } from "@tanstack/react-virtual";
import type { ReviewIssue } from "../../api/types";
import { InlineCodeText } from "./InlineCodeText";
import { useHighlightedLines, type HighlightedLine } from "./highlighter";
import { SEVERITY_BADGE, SEVERITY_LABEL } from "./status";

interface CodeViewerProps {
  path: string;
  content: string;
  truncated: boolean;
  issues: ReviewIssue[];
  focusLine: number | null;
}

type ViewerRow =
  | { kind: "line"; lineNo: number; text: string; tokens?: HighlightedLine; topSeverity?: ReviewIssue["severity"] }
  | { kind: "issue"; lineNo: number; issue: ReviewIssue };

const VIRTUALIZE_THRESHOLD = 200;

const LINE_MARK: Record<ReviewIssue["severity"], string> = {
  high: "border-l-rose-400 bg-rose-500/10",
  medium: "border-l-amber-400 bg-amber-500/10",
  low: "border-l-zinc-400 bg-zinc-500/10",
};

const ISSUE_BORDER: Record<ReviewIssue["severity"], string> = {
  high: "border-l-rose-400/75",
  medium: "border-l-amber-400/75",
  low: "border-l-zinc-500/70",
};

function renderRowContent(item: ViewerRow, focusLine: number | null) {
  if (item.kind === "issue") {
    const { issue, lineNo } = item;
    return (
      <div
        data-issue-line={lineNo}
        className={`my-1.5 ml-12 mr-6 rounded-r-lg border-l-2 bg-white/[0.03] px-3.5 py-2 font-sans ${ISSUE_BORDER[issue.severity]}`}
      >
        <div className="flex items-center gap-2 text-[11px]">
          <span className={`text-[11px] ${SEVERITY_BADGE[issue.severity]}`}>
            {SEVERITY_LABEL[issue.severity]}风险
          </span>
          <span className="font-medium text-zinc-100">
            <InlineCodeText text={issue.title} />
          </span>
        </div>
        <p className="mt-0.5 text-[11px] leading-relaxed text-zinc-400">
          <InlineCodeText text={issue.suggestion} />
        </p>
      </div>
    );
  }

  const focused = focusLine === item.lineNo;
  return (
    <div
      data-line={item.lineNo}
      className={`flex min-w-max border-l-2 ${
        item.topSeverity
          ? LINE_MARK[item.topSeverity]
          : focused
            ? "border-l-zinc-200 bg-zinc-100/10"
            : "border-l-transparent"
      }`}
    >
      <span className="w-12 shrink-0 select-none pr-3 text-right text-[11px] text-zinc-500">
        {item.lineNo}
      </span>
      <span className="whitespace-pre pr-6 text-zinc-200">
        {item.tokens && item.tokens.length > 0
          ? item.tokens.map((tok, ti) => (
              <span key={ti} style={tok.color ? { color: tok.color } : undefined}>
                {tok.content}
              </span>
            ))
          : item.text || " "}
      </span>
    </div>
  );
}

export function CodeViewer({ path, content, truncated, issues, focusLine }: CodeViewerProps) {
  const containerRef = useRef<HTMLDivElement | null>(null);
  const normalized = useMemo(() => content.replace(/\r\n/g, "\n").replace(/\n$/, ""), [content]);
  const lines = useMemo(() => normalized.split("\n"), [normalized]);
  const highlighted = useHighlightedLines(normalized, path);

  const issueMap = useMemo(() => {
    const map = new Map<number, ReviewIssue[]>();
    for (const issue of issues) {
      if (issue.file_path !== path) continue;
      map.set(issue.line, [...(map.get(issue.line) ?? []), issue]);
    }
    return map;
  }, [issues, path]);

  const rows = useMemo<ViewerRow[]>(() => {
    const result: ViewerRow[] = [];
    for (let i = 0; i < lines.length; i += 1) {
      const lineNo = i + 1;
      const lineIssues = issueMap.get(lineNo);
      result.push({
        kind: "line",
        lineNo,
        text: lines[i],
        tokens: highlighted?.[i],
        topSeverity: lineIssues?.[0]?.severity,
      });
      if (lineIssues) {
        for (const issue of lineIssues) {
          result.push({ kind: "issue", lineNo, issue });
        }
      }
    }
    return result;
  }, [lines, issueMap, highlighted]);

  const useVirtual = rows.length > VIRTUALIZE_THRESHOLD;

  const virtualizer = useVirtualizer({
    count: useVirtual ? rows.length : 0,
    getScrollElement: () => containerRef.current,
    estimateSize: (index) => (rows[index]?.kind === "issue" ? 64 : 24),
    measureElement: (el) => {
      const h = el.getBoundingClientRect().height;
      return h > 0 ? h : 24;
    },
    overscan: 20,
    initialRect: { width: 900, height: 600 },
    observeElementRect: (instance, cb) =>
      observeElementRect(instance, (rect) => {
        cb(rect.height > 0 ? rect : { width: rect.width || 900, height: 600 });
      }),
  });

  useEffect(() => {
    if (!focusLine || !containerRef.current) return;
    if (useVirtual) {
      const targetIdx = rows.findIndex((r) => r.kind === "line" && r.lineNo === focusLine);
      if (targetIdx >= 0) {
        virtualizer.scrollToIndex(targetIdx, { align: "center" });
      }
    } else {
      const el = containerRef.current.querySelector<HTMLElement>(`[data-line="${focusLine}"]`);
      if (el && typeof el.scrollIntoView === "function") {
        el.scrollIntoView({ block: "center", behavior: "smooth" });
      }
    }
  }, [focusLine, rows, useVirtual, virtualizer]);

  return (
    <div ref={containerRef} className="h-full overflow-auto bg-[var(--wb-code)] py-2 font-mono text-xs leading-6">
      {!useVirtual ? (
        <div>
          {rows.map((item, idx) => (
            <div key={item.kind === "line" ? `L-${item.lineNo}` : `I-${item.lineNo}-${idx}`}>
              {renderRowContent(item, focusLine)}
            </div>
          ))}
        </div>
      ) : (
        <div
          style={{
            height: `${virtualizer.getTotalSize()}px`,
            width: "100%",
            position: "relative",
          }}
        >
          {virtualizer.getVirtualItems().map((vRow) => {
            const item = rows[vRow.index];
            if (!item) return null;
            return (
              <div
                key={vRow.key}
                data-index={vRow.index}
                ref={virtualizer.measureElement}
                style={{
                  position: "absolute",
                  top: 0,
                  left: 0,
                  width: "100%",
                  transform: `translateY(${vRow.start}px)`,
                }}
              >
                {renderRowContent(item, focusLine)}
              </div>
            );
          })}
        </div>
      )}
      {truncated && (
        <div className="border-t border-[#2a2a2a] px-4 py-2 font-sans text-[11px] text-zinc-500">
          文件较长，仅展示前 {lines.length} 行
        </div>
      )}
    </div>
  );
}
