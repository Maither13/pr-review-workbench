import { fireEvent, render, screen } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { CodeViewer } from "../components/common/CodeViewer";
import { DiffViewer, parseUnifiedDiff } from "../components/common/DiffViewer";
import { highlightCodeSync } from "../components/common/highlighter";
import { HitlApprovalCard } from "../components/ApprovalPanel/HitlApprovalCard";
import { NewRunForm } from "../components/common/NewRunForm";
import { Sidebar, buildChangedFileTree } from "../components/Sidebar/Sidebar";
import { createRunView, useRunStore } from "../stores/useRunStore";

const SAMPLE_DIFF = `--- a/auth.py
+++ b/auth.py
@@ -10,3 +10,3 @@ def is_token_expired(exp, now):
     current = now
-    return current > exp
+    return current >= exp
`;

describe("DiffViewer & diff helpers", () => {
  it("parses unified diff with smart soft-wrap enabled by default and toggles cleanly", () => {
    const rows = parseUnifiedDiff(SAMPLE_DIFF);
    expect(rows.some((r) => r.kind === "file" && r.text === "auth.py")).toBe(true);
    expect(rows.some((r) => r.kind === "del")).toBe(true);
    expect(rows.some((r) => r.kind === "add")).toBe(true);

    const { container } = render(<DiffViewer diff={SAMPLE_DIFF} emptyText="empty" summary="修复边界条件" />);
    expect(screen.getByText("auth.py")).toBeInTheDocument();
    expect(screen.getByText("修复边界条件")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "双栏" })).not.toBeInTheDocument();

    const wrapBtn = screen.getByRole("button", { name: "自动换行" });
    expect(wrapBtn).toHaveAttribute("aria-pressed", "true");
    fireEvent.click(wrapBtn);
    expect(wrapBtn).toHaveAttribute("aria-pressed", "false");
    expect(container.textContent).toContain("return current >= exp");
  });

  it("highlights code keywords synchronously via pure-JS Shiki engine across multi-file diffs", () => {
    const tokens = highlightCodeSync("def is_token_expired(exp, now):\n    return now >= exp", "auth.py");
    expect(tokens).not.toBeNull();
    const defTok = tokens?.[0]?.find((t) => t.content === "def");
    const retTok = tokens?.[1]?.find((t) => t.content === "return");
    expect(defTok?.color).toBeTruthy();
    expect(retTok?.color).toBeTruthy();

    const multiDiff = `${SAMPLE_DIFF}--- a/config.json\n+++ b/config.json\n@@ -1,2 +1,2 @@\n {\n-  "strict": false\n+  "strict": true\n }\n`;
    const { container } = render(<DiffViewer diff={multiDiff} emptyText="empty" />);
    const coloredSpans = Array.from(container.querySelectorAll("span")).filter((el) => Boolean(el.style.color));
    expect(coloredSpans.length).toBeGreaterThan(4);
    expect(coloredSpans.some((el) => el.textContent === "return")).toBe(true);
    expect(coloredSpans.some((el) => el.textContent === "true")).toBe(true);
  });
});

describe("CodeViewer", () => {
  it("renders virtualized lines and inline review annotations", () => {
    render(
      <CodeViewer
        path="auth.py"
        content={"def is_token_expired(exp, now):\n    return now > exp\n"}
        truncated={false}
        issues={[
          {
            file_path: "auth.py",
            line: 2,
            severity: "high",
            title: "边界条件错误",
            suggestion: "将 > 改为 >=",
          },
        ]}
        focusLine={2}
      />
    );
    expect(screen.getByText("边界条件错误")).toBeInTheDocument();
    expect(screen.getByText(/将 > 改为 >=/)).toBeInTheDocument();
  });

  it("virtualizes large files (>200 lines) to bound DOM node count", () => {
    const bigSource = Array.from({ length: 500 }, (_, i) => `val_${i + 1} = ${i + 1}`).join("\n");
    const { container } = render(
      <CodeViewer path="big.py" content={bigSource} truncated={false} issues={[]} focusLine={null} />
    );
    const renderedLines = container.querySelectorAll("[data-line]");
    expect(renderedLines.length).toBeGreaterThan(0);
    expect(renderedLines.length).toBeLessThan(120);
  });
});

describe("useRunStore slices & responsive layout", () => {
  beforeEach(() => {
    useRunStore.setState({
      mode: "mock",
      sidebarOpen: true,
      drawerOpen: false,
      drawerTab: "timeline",
      runs: [],
      views: {},
      activeThreadId: null,
      errorMessage: null,
      notice: null,
    });
  });

  it("enforces mutual exclusion between sidebar and drawer on narrow viewports (<1280px)", () => {
    Object.defineProperty(window, "innerWidth", { value: 1180, configurable: true });
    useRunStore.getState().openDrawer("approval");
    expect(useRunStore.getState().drawerOpen).toBe(true);
    expect(useRunStore.getState().sidebarOpen).toBe(false);

    useRunStore.getState().toggleSidebar();
    expect(useRunStore.getState().sidebarOpen).toBe(true);
    expect(useRunStore.getState().drawerOpen).toBe(false);
  });

  it("creates, cancels, and deletes mock runs cleanly", async () => {
    await useRunStore.getState().startRun("evals/demo_repo", "PR-TEST", {
      tokenBudget: 8000,
      maxRetries: 2,
    });
    const tid = useRunStore.getState().activeThreadId;
    expect(tid).toBeTruthy();
    expect(useRunStore.getState().runs).toHaveLength(1);

    await useRunStore.getState().cancelRun(tid!);
    expect(useRunStore.getState().views[tid!].status).toBe("cancelled");

    await useRunStore.getState().deleteRun(tid!);
    expect(useRunStore.getState().runs).toHaveLength(0);
    expect(useRunStore.getState().activeThreadId).toBeNull();
  });
});

describe("NewRunForm & HitlApprovalCard", () => {
  it("submits advanced diff_spec, github_pr_url, and test_command options", () => {
    const startMock = vi.fn().mockResolvedValue(undefined);
    useRunStore.setState({ startRun: startMock, mode: "mock", isStarting: false });

    render(<NewRunForm variant="hero" />);
    fireEvent.click(screen.getByText(/高级选项/));
    fireEvent.change(screen.getByPlaceholderText("working_tree / main..HEAD"), {
      target: { value: "working_tree" },
    });
    fireEvent.change(screen.getByPlaceholderText("https://github.com/owner/repo/pull/123"), {
      target: { value: "https://github.com/Maither13/pr-review-workbench/pull/1" },
    });
    fireEvent.change(screen.getByPlaceholderText("留空自动检测 pytest/npm/go"), {
      target: { value: "pytest -k auth" },
    });
    fireEvent.click(screen.getByRole("button", { name: "启动审查" }));

    expect(startMock).toHaveBeenCalledWith(
      "evals/demo_repo",
      "PR-42",
      expect.objectContaining({
        diffSpec: "working_tree",
        githubPrUrl: "https://github.com/Maither13/pr-review-workbench/pull/1",
        testCommand: "pytest -k auth",
      })
    );
  });

  it("shows opt-in GitHub PR review checkbox when githubPrUrl is set", () => {
    const submitMock = vi.fn().mockResolvedValue(undefined);
    useRunStore.setState({ submitApproval: submitMock, isSubmittingApproval: false });

    const view = createRunView({
      threadId: "thr_demo",
      githubPrUrl: "https://github.com/Maither13/pr-review-workbench/pull/7",
      pendingApproval: {
        approval_id: "apr_1",
        patch_diff: SAMPLE_DIFF,
        summary: "修复完成",
        issues_count: 1,
      },
    });
    render(<HitlApprovalCard view={view} />);

    const ghCheckbox = screen.getByLabelText("批准后同步发表 GitHub PR 审查评论");
    expect(ghCheckbox).not.toBeChecked();
    fireEvent.click(ghCheckbox);
    fireEvent.click(screen.getByRole("button", { name: "批准" }));

    expect(submitMock).toHaveBeenCalledWith("approve", "", false, true);
  });
});

describe("Sidebar collapsible changed-files tree", () => {
  it("groups nested paths with single-dir compaction and wraps root-only files under repo folder", () => {
    const nested = buildChangedFileTree([
      { path: "src/auth/token.py", additions: 2, deletions: 2, risk: "high", summary: "fix exp" },
      { path: "src/auth/middleware.py", additions: 5, deletions: 1, risk: "low", summary: "" },
      { path: "tests/test_token.py", additions: 14, deletions: 0, risk: "low", summary: "" },
    ]);
    expect(nested).toHaveLength(2);
    expect(nested[0]).toMatchObject({ kind: "dir", name: "src/auth" });
    expect(nested[1]).toMatchObject({ kind: "dir", name: "tests" });

    const rootOnly = buildChangedFileTree(
      [
        { path: "auth.py", additions: 14, deletions: 4, risk: "high", summary: "" },
        { path: "test_auth.py", additions: 15, deletions: 0, risk: "low", summary: "" },
      ],
      "evals/demo_repo"
    );
    expect(rootOnly).toHaveLength(1);
    expect(rootOnly[0]).toMatchObject({ kind: "dir", name: "demo_repo" });
  });

  it("toggles folder and section collapse states and selects files from the tree", () => {
    const selectFileMock = vi.fn().mockResolvedValue(undefined);
    const view = createRunView({
      threadId: "thr_tree",
      prId: "PR-142",
      repoPath: "evals/demo_repo",
      changedFiles: [
        { path: "src/auth/token.py", additions: 2, deletions: 2, risk: "high", summary: "JWT 边界" },
        { path: "tests/test_token.py", additions: 14, deletions: 0, risk: "low", summary: "" },
      ],
    });
    useRunStore.setState({
      mode: "mock",
      sidebarOpen: true,
      activeThreadId: "thr_tree",
      runs: [
        {
          run_id: "run_tree",
          thread_id: "thr_tree",
          repo_path: "evals/demo_repo",
          pr_id: "PR-142",
          status: "awaiting_approval",
          token_used: 1200,
          token_budget: 12000,
          retry_count: 1,
          max_retries: 3,
          created_at: "2026-12-30T10:00:00Z",
          updated_at: "2026-12-30T10:00:00Z",
        },
      ],
      views: { thr_tree: view },
      selectedFile: null,
      selectFile: selectFileMock,
    });

    render(<Sidebar />);
    expect(screen.getByText("src/auth")).toBeInTheDocument();
    expect(screen.getByText("token.py")).toBeInTheDocument();

    // Collapse folder src/auth -> hides token.py
    const folderBtn = screen.getByRole("button", { name: "src/auth" });
    expect(folderBtn).toHaveAttribute("aria-expanded", "true");
    fireEvent.click(folderBtn);
    expect(folderBtn).toHaveAttribute("aria-expanded", "false");
    expect(screen.queryByText("token.py")).not.toBeInTheDocument();

    // Re-expand and click file
    fireEvent.click(folderBtn);
    fireEvent.click(screen.getByRole("button", { name: /^token\.py/ }));
    expect(selectFileMock).toHaveBeenCalledWith("src/auth/token.py");
  });
});
