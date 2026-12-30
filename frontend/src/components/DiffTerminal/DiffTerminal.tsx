import { Loader2 } from "lucide-react";
import { useActiveView, useRunStore, type BottomTab } from "../../stores/useRunStore";
import { CodeViewer } from "../common/CodeViewer";
import { DiffViewer } from "../common/DiffViewer";
import { InlineCodeText } from "../common/InlineCodeText";
import { NewRunForm } from "../common/NewRunForm";
import { SEVERITY_BADGE, SEVERITY_LABEL } from "../common/status";
import { ExecutionsList } from "./ExecutionsList";
import { TerminalView } from "./TerminalView";

const TABS: { id: BottomTab; label: string }[] = [
  { id: "patch", label: "补丁" },
  { id: "raw", label: "原始改动" },
  { id: "source", label: "源码" },
  { id: "terminal", label: "终端" },
  { id: "executions", label: "测试记录" },
];

const ISSUE_ACCENT: Record<string, string> = {
  high: "border-l-rose-400/80",
  medium: "border-l-amber-400/80",
  low: "border-l-zinc-500/70",
};

export function DiffTerminal() {
  const view = useActiveView();
  const mode = useRunStore((s) => s.mode);
  const bottomTab = useRunStore((s) => s.bottomTab);
  const setBottomTab = useRunStore((s) => s.setBottomTab);
  const selectedFile = useRunStore((s) => s.selectedFile);
  const filePreview = useRunStore((s) => s.filePreview);
  const filePreviewLoading = useRunStore((s) => s.filePreviewLoading);
  const focusLine = useRunStore((s) => s.focusLine);
  const rawDiffLoading = useRunStore((s) => s.rawDiffLoading);
  const selectFile = useRunStore((s) => s.selectFile);
  const openFullLog = useRunStore((s) => s.openFullLog);

  if (!view.threadId) {
    return (
      <section className="flex flex-1 flex-col items-center justify-center overflow-y-auto px-6 py-12">
        <div className="w-full max-w-[460px]">
          <h1 className="text-center text-[22px] font-medium tracking-tight text-zinc-100 [text-wrap:balance]">
            自动审查 Pull Request
          </h1>
          <p className="mt-2 text-center text-[13px] leading-relaxed text-zinc-400 [text-wrap:pretty]">
            分析改动、运行测试并生成修复补丁，合入前由你确认。
          </p>

          <div className="mt-7 rounded-2xl border border-white/[0.08] bg-[#19191d] p-5 shadow-[0_16px_44px_rgba(0,0,0,0.35)]">
            <NewRunForm variant="hero" />
            <p className="mt-3 text-center text-xs text-zinc-500">
              {mode === "mock" ? "当前为浏览器内演示数据，无需启动后端即可体验。" : "已连接实时后端，审查结果将实时同步。"}
            </p>
          </div>

          <div className="mt-7 flex items-center justify-center gap-4 text-xs text-zinc-500">
            <span>1. 分析与审查</span>
            <span className="text-zinc-700">→</span>
            <span>2. 测试与修复</span>
            <span className="text-zinc-700">→</span>
            <span>3. 人工确认</span>
          </div>
        </div>
      </section>
    );
  }

  const badges: Partial<Record<BottomTab, number>> = {
    patch: view.reviewIssues.length,
    terminal: view.terminalLines.length,
    executions: view.executions.length,
  };

  const rightInfo: Record<BottomTab, string> = {
    patch: view.proposedPatch ? `已生成补丁` : "",
    raw: view.diffHash ? `diff ${view.diffHash.slice(0, 10)}${view.cacheHit ? " · 缓存" : ""}` : "",
    source: selectedFile ?? "",
    terminal: "实时输出",
    executions: "点击条目可展开日志",
  };

  return (
    <section className="flex min-h-0 flex-1 flex-col">
      <div className="flex h-10 shrink-0 items-center justify-between gap-4 border-b border-white/[0.06] px-6 text-xs">
        <div className="flex items-center gap-5">
          {TABS.map(({ id, label }) => {
            const active = bottomTab === id;
            const count = badges[id];
            return (
              <button
                key={id}
                type="button"
                onClick={() => setBottomTab(id)}
                className={`relative flex shrink-0 items-center gap-1.5 whitespace-nowrap py-2.5 transition-colors ${
                  active ? "font-medium text-zinc-100" : "text-zinc-500 hover:text-zinc-300"
                }`}
              >
                {label}
                {count !== undefined && count > 0 && (
                  <span className="font-mono text-xs text-zinc-500">{count}</span>
                )}
                {active && (
                  <span className="absolute inset-x-0 bottom-0 h-[1.5px] rounded-full bg-zinc-200" />
                )}
              </button>
            );
          })}
        </div>
        {rightInfo[bottomTab] && (
          <span className="truncate font-mono text-xs text-zinc-500">{rightInfo[bottomTab]}</span>
        )}
      </div>

      <div className="min-h-0 flex-1 overflow-hidden">
        {bottomTab === "patch" && (
          <div className="wb-scroll h-full overflow-y-auto px-6 py-5">
            <div className="space-y-4">
              {view.patchValidationError && (
                <div className="rounded-xl border border-rose-400/20 bg-rose-400/[0.06] px-4 py-2.5 text-xs text-rose-200">
                  补丁未通过安全校验：{view.patchValidationError}
                </div>
              )}
              {view.patchApplied && (
                <div className="rounded-xl border border-emerald-400/20 bg-emerald-400/[0.06] px-4 py-2.5 text-xs text-emerald-200">
                  补丁已写入仓库：{view.appliedFiles.join(", ")}
                </div>
              )}

              {view.reviewIssues.length > 0 && (
                <div className="space-y-2">
                  {view.reviewIssues.map((issue, idx) => (
                    <button
                      key={`${issue.file_path}-${issue.line}-${idx}`}
                      type="button"
                      onClick={() => void selectFile(issue.file_path, issue.line)}
                      title="点击跳转到源码对应行"
                      className={`w-full rounded-xl border border-white/[0.06] border-l-2 bg-white/[0.02] px-4 py-3 text-left transition-colors hover:bg-white/[0.045] ${
                        ISSUE_ACCENT[issue.severity] ?? ISSUE_ACCENT.low
                      }`}
                    >
                      <div className="flex flex-wrap items-center gap-2 text-xs">
                        <span className={`font-medium ${SEVERITY_BADGE[issue.severity]}`}>
                          {SEVERITY_LABEL[issue.severity]}风险
                        </span>
                        <span className="font-medium text-zinc-100">
                          <InlineCodeText text={issue.title} />
                        </span>
                        <span className="ml-auto font-mono text-xs text-zinc-400">
                          {issue.file_path}:{issue.line}
                        </span>
                      </div>
                      <p className="mt-1 text-xs leading-relaxed text-zinc-400">
                        <InlineCodeText text={issue.suggestion} />
                      </p>
                    </button>
                  ))}
                </div>
              )}

              <DiffViewer
                diff={view.proposedPatch}
                summary={view.patchSummary || undefined}
                emptyText="还没有生成补丁。测试失败后，会自动在这里给出修改。"
              />
            </div>
          </div>
        )}

        {bottomTab === "raw" && (
          <div className="wb-scroll h-full overflow-y-auto px-6 py-5">
            {rawDiffLoading ? (
              <div className="flex items-center gap-2 text-xs text-zinc-400">
                <Loader2 className="h-3.5 w-3.5 animate-spin" /> 加载原始改动…
              </div>
            ) : (
              <DiffViewer diff={view.rawDiff} emptyText="解析完成后，可在这里查看 PR 原始改动。" />
            )}
          </div>
        )}

        {bottomTab === "source" &&
          (!selectedFile ? (
            <div className="flex h-full items-center justify-center text-xs text-zinc-500">
              点击左侧文件或补丁中的问题，在这里预览源码
            </div>
          ) : filePreviewLoading || !filePreview ? (
            <div className="flex h-full items-center justify-center gap-2 text-xs text-zinc-400">
              <Loader2 className="h-3.5 w-3.5 animate-spin" /> 读取 {selectedFile}…
            </div>
          ) : (
            <CodeViewer
              path={filePreview.path}
              content={filePreview.content}
              truncated={filePreview.truncated}
              issues={view.reviewIssues}
              focusLine={focusLine}
            />
          ))}

        {bottomTab === "terminal" && <TerminalView lines={view.terminalLines} />}

        {bottomTab === "executions" && (
          <ExecutionsList executions={view.executions} onOpenLog={(id) => void openFullLog(id)} />
        )}
      </div>
    </section>
  );
}
