import { Fragment, useEffect, useMemo, useRef } from "react";
import type { ReviewIssue } from "../../api/types";
import { InlineCodeText } from "./InlineCodeText";
import { SEVERITY_BADGE, SEVERITY_LABEL } from "./status";

interface CodeViewerProps {
  path: string;
  content: string;
  truncated: boolean;
  issues: ReviewIssue[];
  focusLine: number | null;
}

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

export function CodeViewer({ path, content, truncated, issues, focusLine }: CodeViewerProps) {
  const containerRef = useRef<HTMLDivElement | null>(null);
  const lines = useMemo(() => content.replace(/\r\n/g, "\n").replace(/\n$/, "").split("\n"), [content]);

  const issueMap = useMemo(() => {
    const map = new Map<number, ReviewIssue[]>();
    for (const issue of issues) {
      if (issue.file_path !== path) continue;
      map.set(issue.line, [...(map.get(issue.line) ?? []), issue]);
    }
    return map;
  }, [issues, path]);

  useEffect(() => {
    if (!focusLine || !containerRef.current) return;
    const el = containerRef.current.querySelector<HTMLElement>(`[data-line="${focusLine}"]`);
    el?.scrollIntoView({ block: "center", behavior: "smooth" });
  }, [focusLine, content]);

  return (
    <div ref={containerRef} className="h-full overflow-auto bg-[var(--wb-code)] py-2 font-mono text-xs leading-6">
      {lines.map((text, i) => {
        const lineNo = i + 1;
        const lineIssues = issueMap.get(lineNo);
        const topSeverity = lineIssues?.[0]?.severity;
        const focused = focusLine === lineNo;
        return (
          <Fragment key={lineNo}>
            <div
              data-line={lineNo}
              className={`flex min-w-max border-l-2 ${
                topSeverity ? LINE_MARK[topSeverity] : focused ? "border-l-zinc-200 bg-zinc-100/10" : "border-l-transparent"
              }`}
            >
              <span className="w-12 shrink-0 select-none pr-3 text-right text-[11px] text-zinc-500">{lineNo}</span>
              <span className="whitespace-pre pr-6 text-zinc-200">{text || " "}</span>
            </div>
            {lineIssues?.map((issue, idx) => (
              <div
                key={`${lineNo}-${idx}`}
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
            ))}
          </Fragment>
        );
      })}
      {truncated && (
        <div className="border-t border-[#2a2a2a] px-4 py-2 font-sans text-[11px] text-zinc-500">
          文件较长，仅展示前 {lines.length} 行
        </div>
      )}
    </div>
  );
}
