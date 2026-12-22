import type { NodeRuntimeStatus, RiskLevel, RunStatus } from "../../api/types";

export const STATUS_LABEL: Record<RunStatus, string> = {
  queued: "排队中",
  running: "执行中",
  awaiting_approval: "待审批",
  completed: "已完成",
  rejected: "已驳回",
  circuit_broken: "已停止",
  failed: "失败",
};

export const STATUS_BADGE: Record<RunStatus, string> = {
  queued: "bg-transparent text-zinc-400 border-zinc-700",
  running: "bg-transparent text-zinc-200 border-zinc-600",
  awaiting_approval: "bg-transparent text-amber-300 border-zinc-600",
  completed: "bg-transparent text-emerald-300 border-zinc-600",
  rejected: "bg-transparent text-rose-300 border-zinc-600",
  circuit_broken: "bg-transparent text-orange-300 border-zinc-600",
  failed: "bg-transparent text-red-300 border-zinc-600",
};

export const RUN_DOT: Record<RunStatus, string> = {
  queued: "bg-zinc-400",
  running: "bg-zinc-200 animate-pulse",
  awaiting_approval: "bg-amber-400 animate-pulse",
  completed: "bg-emerald-400",
  rejected: "bg-rose-400",
  circuit_broken: "bg-orange-400",
  failed: "bg-red-500",
};

export const RISK_DOT: Record<RiskLevel, string> = {
  high: "bg-rose-400",
  medium: "bg-amber-400",
  low: "bg-emerald-400",
};

export const SEVERITY_BADGE: Record<RiskLevel, string> = {
  high: "bg-transparent text-rose-300 border-transparent",
  medium: "bg-transparent text-amber-300 border-transparent",
  low: "bg-transparent text-zinc-400 border-transparent",
};

export const SEVERITY_LABEL: Record<RiskLevel, string> = { high: "高", medium: "中", low: "低" };

export const STATUS_DOT: Record<RunStatus, string> = {
  queued: "bg-zinc-500",
  running: "bg-zinc-200 node-running",
  awaiting_approval: "bg-amber-400",
  completed: "bg-emerald-400",
  rejected: "bg-rose-400",
  circuit_broken: "bg-orange-400",
  failed: "bg-red-400",
};

export const STATUS_PILL: Record<RunStatus, string> = {
  queued: "bg-white/[0.06] text-zinc-300",
  running: "bg-white/[0.08] text-zinc-100",
  awaiting_approval: "bg-amber-400/15 text-amber-200",
  completed: "bg-emerald-400/15 text-emerald-200",
  rejected: "bg-rose-400/15 text-rose-200",
  circuit_broken: "bg-orange-400/15 text-orange-200",
  failed: "bg-red-400/15 text-red-200",
};

export const NODE_SHORT_LABEL: Record<string, string> = {
  diff_planner: "解析",
  code_reviewer: "审查",
  sandbox_runner: "测试",
  self_healing_fixer: "修复",
  hitl_gate: "审批",
};

export const NODE_LABEL: Record<string, string> = {
  diff_planner: "解析变更",
  code_reviewer: "代码审查",
  sandbox_runner: "沙箱测试",
  self_healing_fixer: "自动修复",
  hitl_gate: "人工审批",
};

export const NODE_STATUS_LABEL: Record<NodeRuntimeStatus | string, string> = {
  idle: "未开始",
  running: "进行中",
  completed: "完成",
  failed: "失败",
  waiting: "等待中",
};

export const NODE_STATUS_TEXT: Record<NodeRuntimeStatus | string, string> = {
  idle: "text-zinc-400",
  running: "text-zinc-200",
  completed: "text-emerald-300",
  failed: "text-rose-300",
  waiting: "text-amber-300",
};
