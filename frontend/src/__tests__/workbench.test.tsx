import { fireEvent, render, screen } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { CodeViewer } from "../components/common/CodeViewer";
import { DiffViewer, buildSplitPairs, parseUnifiedDiff } from "../components/common/DiffViewer";
import { HitlApprovalCard } from "../components/ApprovalPanel/HitlApprovalCard";
import { NewRunForm } from "../components/common/NewRunForm";
import { createRunView, useRunStore } from "../stores/useRunStore";

const SAMPLE_DIFF = `--- a/auth.py
+++ b/auth.py
@@ -10,3 +10,3 @@ def is_token_expired(exp, now):
     current = now
-    return current > exp
+    return current >= exp
`;

describe("DiffViewer & diff helpers", () => {
  it("parses unified diff and switches between unified and split view", () => {
    const rows = parseUnifiedDiff(SAMPLE_DIFF);
    expect(rows.some((r) => r.kind === "file" && r.text === "auth.py")).toBe(true);
    const pairs = buildSplitPairs(rows);
    expect(pairs.some((p) => p.kind === "pair" && p.left?.kind === "del" && p.right?.kind === "add")).toBe(true);

    render(<DiffViewer diff={SAMPLE_DIFF} emptyText="empty" summary="修复边界条件" />);
    expect(screen.getByText("auth.py")).toBeInTheDocument();
    expect(screen.getByText("修复边界条件")).toBeInTheDocument();

    const splitBtn = screen.getByRole("button", { name: "双栏" });
    fireEvent.click(splitBtn);
    expect(splitBtn).toHaveAttribute("aria-pressed", "true");
    expect(screen.getByText(/return current >= exp/)).toBeInTheDocument();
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
