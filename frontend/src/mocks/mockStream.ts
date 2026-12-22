import type { AgentNodeId, ChangedFile, CheckpointItem, ReviewIssue } from "../api/types";

/** Mirrors evals/demo_repo so Mock Demo mode looks identical to a live backend run. */
export const MOCK_FILES: Record<string, string> = {
  "auth.py": `from __future__ import annotations

import time


def is_token_expired(exp: int, now: int | None = None) -> bool:
    """Return True if token expiration timestamp has been reached.

    Intentional demo defect: uses strict \`>\` instead of \`>=\`, failing exact-boundary checks.
    """
    current = int(time.time()) if now is None else now
    return current > exp


def validate_scopes(required: list[str], granted: list[str]) -> bool:
    """Return True if all required scopes are present in granted scopes.

    Intentional demo defect: uses \`any()\` instead of \`all()\`.
    """
    return any(scope in granted for scope in required)
`,
  "test_auth.py": `from auth import is_token_expired, validate_scopes


def test_token_valid_before_expiry():
    assert is_token_expired(exp=1700000100, now=1700000000) is False


def test_token_expired_at_exact_boundary():
    assert is_token_expired(exp=1700000000, now=1700000000) is True


def test_validate_scopes_requires_all():
    assert validate_scopes(["read", "write"], ["read"]) is False
    assert validate_scopes(["read", "write"], ["read", "write", "admin"]) is True
`,
};

export const MOCK_PATCH_DIFF = `--- a/auth.py
+++ b/auth.py
@@ -10,11 +10,11 @@ def is_token_expired(exp: int, now: int | None = None) -> bool:
     """
     current = int(time.time()) if now is None else now
-    return current > exp
+    return current >= exp
 
 
 def validate_scopes(required: list[str], granted: list[str]) -> bool:
     """Return True if all required scopes are present in granted scopes.
 
     Intentional demo defect: uses \`any()\` instead of \`all()\`.
     """
-    return any(scope in granted for scope in required)
+    return all(scope in granted for scope in required)`;

export const MOCK_PATCH_DIFF_REVISED = `--- a/auth.py
+++ b/auth.py
@@ -10,11 +10,12 @@ def is_token_expired(exp: int, now: int | None = None) -> bool:
     """
     current = int(time.time()) if now is None else now
-    return current > exp
+    # RFC 7519: a token MUST be rejected once now >= exp (inclusive boundary).
+    return current >= exp
 
 
 def validate_scopes(required: list[str], granted: list[str]) -> bool:
     """Return True if all required scopes are present in granted scopes.
 
     Intentional demo defect: uses \`any()\` instead of \`all()\`.
     """
-    return any(scope in granted for scope in required)
+    return all(scope in granted for scope in required)`;

export const MOCK_RAW_DIFF = Object.entries(MOCK_FILES)
  .map(([path, content]) => {
    const lines = content.replace(/\n$/, "").split("\n");
    return [
      `diff --git a/${path} b/${path}`,
      `--- a/${path}`,
      `+++ b/${path}`,
      `@@ -0,0 +1,${lines.length} @@ snapshot`,
      ...lines.map((line) => `+${line}`),
    ].join("\n");
  })
  .join("\n");

export const MOCK_DIFF_HASH = "9f3c1e7a52b04d8e6a1f0c2b7d94e3a8c5b16f07e2d9a4c3b8e1f6a0d7c25b94";

export const MOCK_AST_CONTEXTS: string[] = [
  "[auth.py] imports=[__future__.annotations, time] | symbols=[function:is_token_expired(L6-L12), function:validate_scopes(L15-L20)] | touched=[is_token_expired, validate_scopes]",
  "[test_auth.py] imports=[auth.is_token_expired, auth.validate_scopes] | symbols=[function:test_token_valid_before_expiry(L4-L5), function:test_token_expired_at_exact_boundary(L8-L9), function:test_validate_scopes_requires_all(L12-L14)] | touched=[module-level]",
];

export const MOCK_CHANGED_FILES: ChangedFile[] = [
  {
    path: "auth.py",
    risk: "high",
    additions: 20,
    deletions: 0,
    summary: "Token 过期判断和权限校验",
  },
  {
    path: "test_auth.py",
    risk: "low",
    additions: 14,
    deletions: 0,
    summary: "过期时间戳的边界和权限校验测试",
  },
];

export const MOCK_REVIEW_ISSUES: ReviewIssue[] = [
  {
    file_path: "auth.py",
    line: 12,
    severity: "high",
    title: "到期那一秒 Token 仍然有效",
    suggestion: "把 `current > exp` 改成 `current >= exp`，RFC 7519 规定到达 exp 即失效。",
  },
  {
    file_path: "auth.py",
    line: 20,
    severity: "medium",
    title: "只要有一个权限匹配就放行，可能越权",
    suggestion: "把 `any(...)` 改成 `all(...)`，要求所有必需权限都具备。",
  },
];

/** Simulates writing an approved patch into the (mock) repository. */
export function applyMockPatch(original: string, patch: string): string {
  const expiredFix = patch.includes("RFC 7519")
    ? "    # RFC 7519: a token MUST be rejected once now >= exp (inclusive boundary).\n    return current >= exp"
    : "    return current >= exp";
  return original
    .replace("    return current > exp", expiredFix)
    .replace("return any(scope in granted for scope in required)", "return all(scope in granted for scope in required)");
}

export function classifyLogLevel(line: string): "info" | "error" | "warn" {
  if (
    line.startsWith("E ") ||
    line.includes("FAILED") ||
    line.includes("AssertionError") ||
    /\d+ failed/.test(line)
  ) {
    return "error";
  }
  if (line.startsWith(">")) return "warn";
  return "info";
}

export interface MockExecution {
  exec_id: string;
  container_id: string;
  exit_code: number;
  duration_ms: number;
  log: string;
}

export interface MockStreamStep {
  delayMs: number;
  event: "node_state" | "sandbox_log" | "hitl_interrupt";
  data: Record<string, unknown>;
  checkpoint?: Omit<CheckpointItem, "created_at">;
  execution?: MockExecution;
  patch?: string;
}

let checkpointSeq = 0;
let execSeq = 0;

class MockScript {
  readonly steps: MockStreamStep[] = [];
  private parent: string | null;
  private token: number;
  private readonly threadId: string;

  constructor(threadId: string, parentCheckpointId: string | null, tokenBase: number) {
    this.threadId = threadId;
    this.parent = parentCheckpointId;
    this.token = tokenBase;
  }

  private makeCheckpoint(node: AgentNodeId, next: string | null, state: Record<string, unknown>) {
    checkpointSeq += 1;
    const id = `ckpt_${this.threadId.slice(-4)}_${String(checkpointSeq).padStart(3, "0")}_${node}`;
    const item: Omit<CheckpointItem, "created_at"> = {
      checkpoint_id: id,
      parent_id: this.parent,
      node,
      next_node: next,
      state: { thread_id: this.threadId, token_used: this.token, ...state },
    };
    this.parent = id;
    return item;
  }

  running(delayMs: number, node: AgentNodeId, retry: number, summary: string) {
    this.steps.push({ delayMs, event: "node_state", data: { node, status: "running", retry, summary } });
  }

  finish(
    delayMs: number,
    node: AgentNodeId,
    status: "completed" | "failed",
    retry: number,
    summary: string,
    opts: {
      tokenAdd?: number;
      next: string | null;
      state?: Record<string, unknown>;
      exitCode?: number;
      execution?: MockExecution;
      patch?: string;
    }
  ) {
    this.token += opts.tokenAdd ?? 0;
    this.steps.push({
      delayMs,
      event: "node_state",
      data: {
        node,
        status,
        retry,
        summary,
        token_used: this.token,
        ...(opts.exitCode !== undefined ? { exit_code: opts.exitCode } : {}),
      },
      checkpoint: this.makeCheckpoint(node, opts.next, { retry_count: retry, ...(opts.state ?? {}) }),
      execution: opts.execution,
      patch: opts.patch,
    });
  }

  log(delayMs: number, line: string) {
    this.steps.push({ delayMs, event: "sandbox_log", data: { line, level: classifyLogLevel(line) } });
  }

  interrupt(delayMs: number, approvalId: string, retry: number, summary: string, patch: string) {
    this.steps.push({
      delayMs,
      event: "node_state",
      data: {
        node: "hitl_gate",
        status: "waiting",
        retry,
        summary: "测试已通过，等你看一眼补丁再决定是否合入",
      },
    });
    this.steps.push({
      delayMs: 120,
      event: "hitl_interrupt",
      data: { approval_id: approvalId, patch_diff: patch, summary, issues_count: MOCK_REVIEW_ISSUES.length },
      checkpoint: this.makeCheckpoint("hitl_gate", "hitl_gate", {
        awaiting_approval: true,
        approval_id: approvalId,
        retry_count: retry,
      }),
    });
  }
}

function failLog(containerId: string): string[] {
  return [
    `[sandbox:${containerId}] network=disabled read_only=true cap_drop=ALL mem=512m pids=64`,
    "$ python -m pytest -q",
    ".FF                                                                      [100%]",
    "=================================== FAILURES ===================================",
    "_____________________ test_token_expired_at_exact_boundary _____________________",
    "",
    "    def test_token_expired_at_exact_boundary():",
    ">       assert is_token_expired(exp=1700000000, now=1700000000) is True",
    "E       assert False is True",
    "E        +  where False = is_token_expired(exp=1700000000, now=1700000000)",
    "",
    "test_auth.py:9: AssertionError",
    "_______________________ test_validate_scopes_requires_all ______________________",
    "",
    "    def test_validate_scopes_requires_all():",
    '>       assert validate_scopes(["read", "write"], ["read"]) is False',
    "E       AssertionError: assert True is False",
    "E        +  where True = validate_scopes(['read', 'write'], ['read'])",
    "",
    "test_auth.py:13: AssertionError",
    "=========================== short test summary info ============================",
    "FAILED test_auth.py::test_token_expired_at_exact_boundary - assert False is True",
    "FAILED test_auth.py::test_validate_scopes_requires_all - AssertionError: asse...",
    "2 failed, 1 passed in 0.14s",
  ];
}

function passLog(containerId: string): string[] {
  return [
    `[sandbox:${containerId}] network=disabled read_only=true cap_drop=ALL mem=512m pids=64`,
    `[sandbox:${containerId}] git apply --ignore-whitespace /tmp/patch.diff -> OK`,
    "$ python -m pytest -q",
    "...                                                                      [100%]",
    "3 passed in 0.11s",
  ];
}

function plannerSegment(s: MockScript) {
  s.running(350, "diff_planner", 0, "读取 PR 变更，整理涉及的函数和依赖");
  s.finish(550, "diff_planner", "completed", 0, "共 2 个文件有改动，涉及 is_token_expired 和 validate_scopes 两个函数", {
    tokenAdd: 420,
    next: "code_reviewer",
    state: { diff_hash: MOCK_DIFF_HASH, changed_files: 2 },
  });
}

function reviewerSegment(s: MockScript) {
  s.running(380, "code_reviewer", 0, "逐个文件审查改动");
  s.finish(650, "code_reviewer", "completed", 0, "发现 2 个问题：1 个高风险，1 个中风险", {
    tokenAdd: 680,
    next: "sandbox_runner",
    state: { review_issues: 2 },
  });
}

function sandboxSegment(s: MockScript, retry: number, pass: boolean) {
  execSeq += 1;
  const execId = `exec_mock${String(execSeq).padStart(3, "0")}`;
  const containerId = `mock-${Math.random().toString(16).slice(2, 8)}`;
  const lines = pass ? passLog(containerId) : failLog(containerId);
  const durationMs = pass ? 812 + retry * 37 : 1046;

  s.running(
    350,
    "sandbox_runner",
    retry,
    retry === 0 ? "在断网的只读容器里跑一遍现有测试" : `打上第 ${retry} 版补丁后重新跑测试`
  );
  for (const line of lines) {
    s.log(pass ? 160 : 70, line);
  }
  s.finish(
    260,
    "sandbox_runner",
    pass ? "completed" : "failed",
    retry,
    pass
      ? `3 个测试全部通过（${(durationMs / 1000).toFixed(1)} 秒），交给你审批`
      : `3 个测试里有 2 个失败（${(durationMs / 1000).toFixed(1)} 秒），转给自动修复`,
    {
      next: pass ? "hitl_gate" : "self_healing_fixer",
      exitCode: pass ? 0 : 1,
      state: { test_exit_code: pass ? 0 : 1 },
      execution: {
        exec_id: execId,
        container_id: containerId,
        exit_code: pass ? 0 : 1,
        duration_ms: durationMs,
        log: lines.join("\n"),
      },
    }
  );
}

function fixerSegment(s: MockScript, retry: number, opts: { feedback?: string; patch: string }): string {
  const next = retry + 1;
  const summary = opts.feedback
    ? `第 ${next} 版补丁（按你的要求重改）：${opts.feedback}`
    : `第 ${next} 版补丁：过期判断改为 \`>=\`，权限校验改为 \`all()\``;
  s.running(
    420,
    "self_healing_fixer",
    next,
    opts.feedback ? `按你的备注重新改补丁` : `根据失败的测试输出写补丁`
  );
  s.finish(700, "self_healing_fixer", "completed", next, summary, {
    tokenAdd: 950,
    next: "sandbox_runner",
    state: { patch_ready: true, instruction_override: opts.feedback ?? "" },
    patch: opts.patch,
  });
  return summary;
}

export function buildMockWorkflowSteps(threadId: string): MockStreamStep[] {
  const s = new MockScript(threadId, null, 0);
  plannerSegment(s);
  reviewerSegment(s);
  sandboxSegment(s, 0, false);
  const summary = fixerSegment(s, 0, { patch: MOCK_PATCH_DIFF });
  sandboxSegment(s, 1, true);
  s.interrupt(280, `apr_${threadId.slice(-6)}_1_0`, 1, summary, MOCK_PATCH_DIFF);
  return s.steps;
}

export function buildMockReviseSteps(
  threadId: string,
  opts: { retry: number; reviseRound: number; feedback: string; parentCheckpointId: string | null; tokenBase: number }
): MockStreamStep[] {
  const s = new MockScript(threadId, opts.parentCheckpointId, opts.tokenBase);
  const summary = fixerSegment(s, opts.retry, { feedback: opts.feedback, patch: MOCK_PATCH_DIFF_REVISED });
  sandboxSegment(s, opts.retry + 1, true);
  s.interrupt(
    280,
    `apr_${threadId.slice(-6)}_${opts.retry + 1}_${opts.reviseRound}`,
    opts.retry + 1,
    summary,
    MOCK_PATCH_DIFF_REVISED
  );
  return s.steps;
}

export function buildMockReplaySteps(
  threadId: string,
  opts: { instruction: string; sourceCheckpointId: string; tokenBase: number }
): MockStreamStep[] {
  const s = new MockScript(threadId, opts.sourceCheckpointId, opts.tokenBase);
  sandboxSegment(s, 0, false);
  const patch = opts.instruction ? MOCK_PATCH_DIFF_REVISED : MOCK_PATCH_DIFF;
  const summary = fixerSegment(s, 0, { feedback: opts.instruction || undefined, patch });
  sandboxSegment(s, 1, true);
  s.interrupt(280, `apr_${threadId.slice(-6)}_1_0`, 1, summary, patch);
  return s.steps;
}
