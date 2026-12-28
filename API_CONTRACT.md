# PR Review Workbench 前后端接口与数据结构契约（API_CONTRACT）

- **契约版本**：`v1.1`（对应后端 `app_version = 0.2.0`）
- **权威源码**：`backend/app/main.py`、`backend/app/api/runs.py`、`backend/app/api/settings.py`、`backend/app/api/schemas.py`、`backend/app/services/event_bus.py`、`backend/app/graph/nodes.py`、`backend/app/graph/state.py`
- **默认本地地址**：`http://127.0.0.1:8000`
- **OpenAPI 自动模式**：`GET /openapi.json`（交互文档 `GET /docs`）

---

## 1. 全局协议约定

- **请求/响应编码**：除 SSE 流接口返回 `text/event-stream` 外，其余接口统一使用 `application/json; charset=utf-8`。
- **时间格式**：所有时间戳字段均为 UTC ISO-8601 字符串，末尾带 `Z`（例：`2026-12-08T07:30:00.123456Z`）。
- **错误响应格式**：
  - 业务/鉴权错误（FastAPI `HTTPException`）：`{"detail": "<error message>"}`
  - 参数校验失败（FastAPI `422 Unprocessable Entity`）：标准 Pydantic 校验错误数组 `{"detail": [...]}`
  - 引擎未就绪：`503 Service Unavailable`（`Workflow engine is not initialized.`）

---

## 2. 后端端点总览（15 个 OpenAPI 路径 / 16 个接口组合）

| # | Method | Path | 成功状态码 | 响应模型 / 类型 | 核心职责 |
| :-: | :--- | :--- | :-: | :--- | :--- |
| 1 | `GET` | `/health` | `200` | `dict[str, str]` | 健康检查与当前 LLM / Sandbox 模式及镜像确认 |
| 2 | `POST` | `/api/v1/runs` | `201` | `RunSummary` | 校验 `repo_path` 白名单并创建 PR 审查任务异步调度 |
| 3 | `GET` | `/api/v1/runs` | `200` | `list[RunSummary]` | 获取历史任务列表（按 `created_at` 倒序，最多 50 条） |
| 4 | `GET` | `/api/v1/runs/{thread_id}` | `200` | `RunDetail` | 获取单次任务全量聚合状态、问题列表、补丁与执行记录 |
| 5 | `GET` | `/api/v1/runs/{thread_id}/stream` | `200` | `text/event-stream` | 订阅实时 SSE 事件流（连接时先回放历史事件） |
| 6 | `POST` | `/api/v1/runs/{thread_id}/approve` | `200` | `ApprovalResponse` | 提交人工审批决策（批准 / 打回重修 / 驳回），唤醒 `interrupt()` |
| 7 | `GET` | `/api/v1/runs/{thread_id}/checkpoints` | `200` | `CheckpointListResponse` | 按时间顺序获取状态机不可变快照链表 |
| 8 | `POST` | `/api/v1/runs/{thread_id}/replay` | `201` | `ReplayRunResponse` | 基于历史 `checkpoint_id` 时间旅行分支重跑 |
| 9 | `GET` | `/api/v1/runs/{thread_id}/diff` | `200` | `RunDiffResponse` | 获取原始 PR Diff（`raw_diff`）与当前自愈补丁（`proposed_patch`） |
| 10 | `GET` | `/api/v1/runs/{thread_id}/files` | `200` | `RepoFileResponse` | 按路径白名单只读获取目标仓库源码文件（拦截路径穿越） |
| 11 | `GET` | `/api/v1/runs/{thread_id}/executions/{exec_id}/log` | `200` | `ExecutionLogResponse` | 获取单次沙箱执行的完整归档日志（突破 4,000 字符截断） |
| 12 | `GET` | `/api/v1/settings/llm` | `200` | `LLMSettingsResponse` | 读取当前生效 LLM 配置（仅脱敏尾号） |
| 13 | `PUT` | `/api/v1/settings/llm` | `200` | `LLMSettingsResponse` | 校验并热切换 LLM 引擎、模型与密钥 |
| 14 | `POST` | `/api/v1/settings/llm/test` | `200` | `LLMTestResponse` | 测试指定 LLM 端点连通性（跨域名禁止复用已存密钥） |
| 15 | `GET` | `/api/v1/settings/sandbox` | `200` | `SandboxSettingsResponse` | 读取当前沙箱模式、Docker 状态与 Linux 发行版预设 |
| 16 | `PUT` | `/api/v1/settings/sandbox` | `200` | `SandboxSettingsResponse` | 校验并热切换沙箱模式与容器镜像 |

> 注：表中按 `Method + Path` 共计 **16 个接口组合**（其中 `/api/v1/runs`、`/api/v1/settings/llm`、`/api/v1/settings/sandbox` 各含 2 个 Method，对应 **13 个独立 Path**；详见 `/openapi.json`）。

---

## 3. 端点详细说明

### 3.1 `GET /health`
健康检查并暴露当前服务端运行模式。

- **Response `200 OK`**
```json
{
  "status": "ok",
  "llm_provider": "mock",
  "llm_model": "deepseek-chat",
  "sandbox_mode": "local",
  "sandbox_image": "pr-workbench-sandbox:latest"
}
```
- `llm_provider`：`"mock" | "openai_compatible"`
- `llm_model`：当前生效模型名称
- `sandbox_mode`：`"mock" | "local" | "docker"`
- `sandbox_image`：当前选中的 Docker 镜像标签

---

### 3.2 `POST /api/v1/runs`
创建新任务，落库初始状态 `queued`，通过全局并发信号量（`MAX_CONCURRENT_RUNS`）异步调度 LangGraph。

- **Request Body**：`CreateRunRequest`
```json
{
  "repo_path": "evals/demo_repo",
  "pr_id": "PR-42",
  "token_budget": 12000,
  "max_retries": 3
}
```
- **Response `201 Created`**：`RunSummary`
```json
{
  "run_id": "run_a1b2c3d4",
  "thread_id": "thr_9f8e7d6c",
  "repo_path": "evals/demo_repo",
  "pr_id": "PR-42",
  "status": "queued",
  "token_used": 0,
  "token_budget": 12000,
  "retry_count": 0,
  "max_retries": 3,
  "created_at": "2026-12-08T07:30:00Z",
  "updated_at": "2026-12-08T07:30:00Z"
}
```
- **Errors**：
  - `403`：`repo_path` 触发路径穿越或绝对路径越权（`PathTraversalError`）
  - `404`：`repo_path` 对应目录不存在

---

### 3.3 `GET /api/v1/runs`
返回任务摘要列表，按 `created_at` 倒序排列（默认上限 50 条）。

- **Response `200 OK`**：`list[RunSummary]`

---

### 3.4 `GET /api/v1/runs/{thread_id}`
获取单次任务的聚合详情，含最新待审批记录（取 `hitl_approvals` 最新一条）与全部沙箱执行记录（按时间正序）。

- **Path Params**：`thread_id: string`
- **Response `200 OK`**：`RunDetail`
- **Errors**：`404`（任务不存在）

---

### 3.5 `GET /api/v1/runs/{thread_id}/stream`
订阅指定 `thread_id` 的 SSE 实时流。

- **Path Params**：`thread_id: string`
- **Response Headers**：
  - `Content-Type: text/event-stream`
  - `Cache-Control: no-cache`
  - `Connection: keep-alive`
  - `X-Accel-Buffering: no`
- **连接与结束行为**：
  1. 建连后立即按时间顺序**重放该 `thread_id` 在内存事件总线中的全部历史事件**；
  2. 若历史事件中已包含 `run_finished`，重放完毕即关闭流；
  3. 否则持续推送实时事件，每 `15s` 无新事件时发送保活注释帧 `: keep-alive\n\n`，直到收到 `run_finished` 后关闭流。
- **Errors**：`404`（任务不存在）

---

### 3.6 `POST /api/v1/runs/{thread_id}/approve`
对处于 `hitl_gate`（`interrupt()` 挂起）的审批单提交决策，以 `Command(resume=...)` 精准唤醒状态机。

- **Path Params**：`thread_id: string`
- **Request Body**：`ApprovalRequest`
```json
{
  "approval_id": "apr_8e7d6c_1_0",
  "decision": "approve",
  "feedback": "最小改动且单测通过",
  "apply_patch": false
}
```
- **三种 `decision` 业务行为**：
  - `"approve"`：结束任务为 `completed`。当 `apply_patch === true` 或（`apply_patch === null/undefined` 且服务端 `AUTO_APPLY_ON_APPROVE=true`）且 `proposed_patch` 非空时，校验白名单后安全落盘至目标仓库，写入 `patch_applied=true` 与 `applied_files`；若落盘冲突或校验失败，终态转为 `failed`。
  - `"revise"`：将 `feedback` 注入 `instruction_override`（在 `self_healing_fixer` 消费后自动清空），`revise_count += 1`，清空旧 `approval_id`、`circuit_breaker_reason`、`error_hashes`，必要时顺延 `max_retries` 并在 Token 已触顶时追加 `4000` 预算余量，路由回 `self_healing_fixer` → `sandbox_runner` → 再次在 `hitl_gate` 生成新 `approval_id` 挂起。
  - `"reject"`：终止任务。若原任务处于熔断转人工状态则终态为 `circuit_broken`，否则为 `rejected`。
- **Response `200 OK`**：`ApprovalResponse`
```json
{
  "thread_id": "thr_9f8e7d6c",
  "approval_id": "apr_8e7d6c_1_0",
  "decision": "approve",
  "status": "resumed"
}
```
- **Errors**：
  - `404`：`thread_id` 或 `approval_id` 不存在
  - `409`：该 `approval_id` 已被处理（`resolved_at` 非空）

---

### 3.7 `GET /api/v1/runs/{thread_id}/checkpoints`
按 `created_at` 升序返回状态机每步跃迁的快照列表。

- **Path Params**：`thread_id: string`
- **Response `200 OK`**：`CheckpointListResponse`
- **Errors**：`404`（任务不存在）

---

### 3.8 `POST /api/v1/runs/{thread_id}/replay`
时间旅行分支重跑：从历史快照 `checkpoint_id` 复刻 `PRGraphState`，创建全新分支任务（`pr_id` 自动附加 `@replay` 后缀），通过 LangGraph `aupdate_state(..., as_node=...)` 从该历史节点之后继续执行。

- **Path Params**：`thread_id: string`（源任务 ID）
- **Request Body**：`ReplayRunRequest`
```json
{
  "checkpoint_id": "ckpt_01_code_reviewer",
  "max_retries": 2,
  "token_budget": 12000,
  "instruction_override": "保持公共函数签名向后兼容"
}
```
- **分支规则**：
  - 源节点属于 `{"diff_planner", "code_reviewer", "sandbox_runner", "self_healing_fixer"}` 时，紧随该节点之后续跑；
  - 若选中终端/挂起节点（如 `hitl_gate`），自动回退以 `as_node="code_reviewer"` 从 `sandbox_runner` 重新验证。
  - 自动清空新分支的 `circuit_breaker_reason`、`error_hashes`、`patch_validation_error`、`patch_applied`、`applied_files`、`revise_count`、`approval_*` 与 `final_*`。
- **Response `201 Created`**：`ReplayRunResponse`
```json
{
  "source_thread_id": "thr_9f8e7d6c",
  "source_checkpoint_id": "ckpt_01_code_reviewer",
  "new_run_id": "run_11223344",
  "new_thread_id": "thr_55667788",
  "status": "queued"
}
```
- **Errors**：`404`（源任务或 `checkpoint_id` 不存在）

---

### 3.9 `GET /api/v1/runs/{thread_id}/diff`
读取该任务的原始 PR Diff（最多保留 `200,000` 字符）与当前自愈补丁。

- **Path Params**：`thread_id: string`
- **Response `200 OK`**：`RunDiffResponse`
```json
{
  "thread_id": "thr_9f8e7d6c",
  "pr_id": "PR-42",
  "diff_hash": "9f3c1e7a...",
  "raw_diff": "diff --git a/auth.py b/auth.py\n...",
  "proposed_patch": "--- a/auth.py\n+++ b/auth.py\n..."
}
```
- **Errors**：`404`（任务不存在）

---

### 3.10 `GET /api/v1/runs/{thread_id}/files`
按路径白名单只读获取目标仓库内的单个源码文件。

- **Path Params**：`thread_id: string`
- **Query Params**：
  - `path: string`（必填，`min_length=1`，相对于该任务 `repo_path` 的路径）
  - `max_lines: int`（可选，默认 `400`，范围 `1..2000`）
- **Response `200 OK`**：`RepoFileResponse`
```json
{
  "thread_id": "thr_9f8e7d6c",
  "path": "auth.py",
  "content": "from __future__ import annotations\n...",
  "truncated": false
}
```
- **Errors**：
  - `403`：路径穿越（含 `..`、绝对路径或符号链接逃逸，触发 `PathTraversalError`）
  - `404`：任务不存在或目标文件不存在

---

### 3.11 `GET /api/v1/runs/{thread_id}/executions/{exec_id}/log`
读取某次沙箱执行的完整归档日志（原始日志全量存于服务端 `LOG_ARCHIVE_DIR`；若归档文件不可用则回退返回 `log_summary` 并置 `from_archive=false`）。

- **Path Params**：`thread_id: string`、`exec_id: string`
- **Response `200 OK`**：`ExecutionLogResponse`
```json
{
  "thread_id": "thr_9f8e7d6c",
  "exec_id": "exec_1a2b3c4d",
  "exit_code": 1,
  "container_id": "a1b2c3d4e5f6",
  "duration_ms": 842,
  "full_log": "...完整未截断 pytest 输出...",
  "from_archive": true
}
```
- **Errors**：`404`（任务或 `exec_id` 不存在）

---

## 4. 完整数据结构（Enums & Schemas）

### 4.1 枚举类型

| 类型名 | 可选取值 | 说明 |
| :--- | :--- | :--- |
| `RunStatus` | `"queued"` \| `"running"` \| `"awaiting_approval"` \| `"completed"` \| `"rejected"` \| `"circuit_broken"` \| `"failed"` | 任务全局生命周期状态（后 4 个为终态） |
| `RiskLevel` | `"high"` \| `"medium"` \| `"low"` | 文件风险等级与代码审查问题严重度 |
| `ApprovalDecision` | `"approve"` \| `"reject"` \| `"revise"` | HITL 人工审批决策 |
| `SSEEventType` | `"node_state"` \| `"sandbox_log"` \| `"hitl_interrupt"` \| `"run_finished"` | SSE 标准事件名 |
| 节点 ID（约定） | `"diff_planner"` \| `"code_reviewer"` \| `"sandbox_runner"` \| `"self_healing_fixer"` \| `"hitl_gate"` | 5 个状态机节点名称 |
| 节点运行态（约定） | `"running"` \| `"completed"` \| `"failed"` \| `"waiting"` | `node_state.data.status` 取值 |

---

### 4.2 请求模型

#### `CreateRunRequest`
| 字段 | 类型 | 必填 | 默认值 | 约束 |
| :--- | :--- | :-: | :--- | :--- |
| `repo_path` | `string` | 否 | `"evals/demo_repo"` | `min_length=1`，相对于服务端 `WORKSPACE_ROOT` |
| `pr_id` | `string` | 否 | `"PR-42"` | `min_length=1` |
| `token_budget` | `int` | 否 | `12000` | `500 <= v <= 500000` |
| `max_retries` | `int` | 否 | `3` | `0 <= v <= 10` |

#### `ApprovalRequest`
| 字段 | 类型 | 必填 | 默认值 | 约束 / 说明 |
| :--- | :--- | :-: | :--- | :--- |
| `approval_id` | `string` | 是 | - | `min_length=1`，匹配当前挂起审批单 ID |
| `decision` | `ApprovalDecision` | 是 | - | `"approve" \| "reject" \| "revise"` |
| `feedback` | `string` | 否 | `""` | 审批备注；`decision="revise"` 时作为补充指令注入 Fixer |
| `apply_patch` | `bool \| null` | 否 | `null` | 仅 `approve` 生效；`null` 时沿用 `AUTO_APPLY_ON_APPROVE` |

#### `ReplayRunRequest`
| 字段 | 类型 | 必填 | 默认值 | 约束 / 说明 |
| :--- | :--- | :-: | :--- | :--- |
| `checkpoint_id` | `string` | 是 | - | `min_length=1`，来自 `/checkpoints` 列表 |
| `max_retries` | `int \| null` | 否 | `null` | `0 <= v <= 10`，缺省继承快照值 |
| `token_budget` | `int \| null` | 否 | `null` | `500 <= v <= 500000`，缺省继承快照值 |
| `instruction_override` | `string` | 否 | `""` | 覆盖或追加给 Fixer 的补充指令 |

---

### 4.3 响应与领域模型

#### `ChangedFile`
| 字段 | 类型 | 默认值 | 说明 |
| :--- | :--- | :--- | :--- |
| `path` | `string` | - | 仓库内相对路径 |
| `risk` | `RiskLevel` | `"low"` | 风险等级（静态审查发现 `high` 问题时会自动升级为 `"high"`） |
| `additions` | `int` | `0` | 新增行数 |
| `deletions` | `int` | `0` | 删除行数 |
| `summary` | `string` | `""` | 文件变更摘要 |

#### `ReviewIssue`
| 字段 | 类型 | 约束 / 说明 |
| :--- | :--- | :--- |
| `file_path` | `string` | 问题所在相对文件路径 |
| `line` | `int` | 行号（`>= 1`） |
| `severity` | `RiskLevel` | 严重等级 |
| `title` | `string` | 问题标题 |
| `suggestion` | `string` | 可执行修复建议 |

#### `PendingApproval`
| 字段 | 类型 | 默认值 | 说明 |
| :--- | :--- | :--- | :--- |
| `approval_id` | `string` | - | 审批单唯一 ID（格式 `apr_<thread后6位>_<retry>_<revise>`） |
| `patch_diff` | `string` | - | 待审批 Unified Diff（无补丁时为 `# No code patch generated.`） |
| `summary` | `string` | - | 补丁或熔断接管摘要 |
| `issues_count` | `int` | `0` | 关联审查问题数量 |
| `decision` | `string \| null` | `null` | 已审批决策；未处理时为 `null` |
| `feedback` | `string \| null` | `null` | 审批意见或重修指令 |
| `created_at` | `string` | - | 创建时间（UTC ISO-8601） |
| `resolved_at` | `string \| null` | `null` | 处理时间；`null` 表示当前处于待审批状态 |

#### `SandboxExecutionRecord`
| 字段 | 类型 | 默认值 | 说明 |
| :--- | :--- | :--- | :--- |
| `exec_id` | `string` | - | 执行记录 ID（`exec_<8位hex>`） |
| `run_id` | `string` | - | 所属任务 `run_id` |
| `container_id` | `string` | - | 容器短 ID / `local-tmp-*` / `mock-sbx-*` / `rejected-before-launch` |
| `exit_code` | `int` | - | `0`=通过，`1`=单测失败，`2`=补丁校验/应用失败，`124`=超时强杀 |
| `log_summary` | `string` | - | 裁剪后日志（超过 `4000` 字符时保留前 `1000` + 后 `3000` 字符） |
| `archive_path` | `string \| null` | `null` | 服务端归档文件路径（仅供内部定位，前端请用 `/executions/{exec_id}/log`） |
| `duration_ms` | `int` | - | 执行耗时（毫秒） |
| `created_at` | `string` | - | 记录时间（UTC ISO-8601） |

#### `RunSummary`
| 字段 | 类型 | 默认值 | 说明 |
| :--- | :--- | :--- | :--- |
| `run_id` | `string` | - | 运行 ID（`run_<8位hex>`） |
| `thread_id` | `string` | - | LangGraph 线程 ID（`thr_<8位hex>`），所有子端点主键 |
| `repo_path` | `string` | - | 目标仓库相对路径 |
| `pr_id` | `string` | - | PR 标识（分支重跑时自动带 `@replay`） |
| `status` | `RunStatus` | - | 当前生命周期状态 |
| `token_used` | `int` | `0` | 已消耗 Token 总数 |
| `token_budget` | `int` | - | Token 熔断上限 |
| `retry_count` | `int` | `0` | 已触发自愈修复轮数 |
| `max_retries` | `int` | `3` | 最大重试上限 |
| `created_at` | `string` | - | 创建时间 |
| `updated_at` | `string` | - | 最后更新时间 |

#### `RunDetail`（继承 `RunSummary` 全部字段，额外包含以下字段）
| 字段 | 类型 | 默认值 | 说明 |
| :--- | :--- | :--- | :--- |
| `diff_hash` | `string` | `""` | PR Diff 内容 SHA-256 哈希 |
| `cache_hit` | `bool` | `false` | `diff_planner` 是否命中缓存（命中时规划消耗 0 Token） |
| `ast_contexts` | `list[string]` | `[]` | 提取的 Python 文件 AST 导入与受影响符号摘要 |
| `changed_files` | `list[ChangedFile]` | `[]` | 变更文件与风险状态列表 |
| `review_issues` | `list[ReviewIssue]` | `[]` | 去重后的静态代码审查问题列表 |
| `proposed_patch` | `string` | `""` | 最新通过安全校验的 Unified Diff 补丁 |
| `patch_summary` | `string` | `""` | 最新补丁修复摘要 |
| `patch_validation_error` | `string \| null` | `null` | 若 Fixer 生成的补丁被安全校验拦截，记录拦截原因 |
| `patch_applied` | `bool` | `false` | 审批通过后是否已落盘写回目标仓库 |
| `applied_files` | `list[string]` | `[]` | 已落盘修改的相对文件列表 |
| `final_report` | `string` | `""` | 终态总结报告 |
| `circuit_breaker_reason` | `string \| null` | `null` | 触发三重熔断时的原因说明 |
| `pending_approval` | `PendingApproval \| null` | `null` | 最新一条审批单（需结合 `resolved_at == null` 判断是否待审） |
| `sandbox_executions` | `list[SandboxExecutionRecord]` | `[]` | 历史沙箱执行记录（时间升序） |

#### `ApprovalResponse`
| 字段 | 类型 | 说明 |
| :--- | :--- | :--- |
| `thread_id` | `string` | 线程 ID |
| `approval_id` | `string` | 审批单 ID |
| `decision` | `ApprovalDecision` | 提交的决策 |
| `status` | `string` | 固定为 `"resumed"` |

#### `ReplayRunResponse`
| 字段 | 类型 | 说明 |
| :--- | :--- | :--- |
| `source_thread_id` | `string` | 源任务 `thread_id` |
| `source_checkpoint_id` | `string` | 分支起点 `checkpoint_id` |
| `new_run_id` | `string` | 新分支 `run_id` |
| `new_thread_id` | `string` | 新分支 `thread_id` |
| `status` | `RunStatus` | 初始状态（`"queued"`） |

#### `CheckpointItem` & `CheckpointListResponse`
- `CheckpointListResponse`: `{ thread_id: string, checkpoints: CheckpointItem[] }`
- `CheckpointItem`:

| 字段 | 类型 | 默认值 | 说明 |
| :--- | :--- | :--- | :--- |
| `checkpoint_id` | `string` | - | 快照唯一 ID |
| `parent_id` | `string \| null` | `null` | 父快照 ID（构成不可变快照链） |
| `node` | `string` | - | 刚完成或挂起的节点名 |
| `next_node` | `string \| null` | `null` | 下一待执行节点名；终态时为 `null` |
| `created_at` | `string` | - | 落盘时间 |
| `state` | `dict[str, Any]` | `{}` | 序列化后的完整 `PRGraphState` 对象 |

#### `RunDiffResponse`
| 字段 | 类型 | 说明 |
| :--- | :--- | :--- |
| `thread_id` | `string` | 线程 ID |
| `pr_id` | `string` | PR 标识 |
| `diff_hash` | `string` | SHA-256 变更哈希 |
| `raw_diff` | `string` | 原始 PR Unified Diff |
| `proposed_patch` | `string` | 自愈生成的 Unified Diff 补丁 |

#### `RepoFileResponse`
| 字段 | 类型 | 默认值 | 说明 |
| :--- | :--- | :--- | :--- |
| `thread_id` | `string` | - | 线程 ID |
| `path` | `string` | - | 请求的相对文件路径 |
| `content` | `string` | - | 文件文本内容（按 `\n` 拼接） |
| `truncated` | `bool` | `false` | 是否超过 `max_lines` 被截断 |

#### `ExecutionLogResponse`
| 字段 | 类型 | 说明 |
| :--- | :--- | :--- |
| `thread_id` | `string` | 线程 ID |
| `exec_id` | `string` | 沙箱执行记录 ID |
| `exit_code` | `int` | 退出码 |
| `container_id` | `string` | 容器/执行器 ID |
| `duration_ms` | `int` | 执行耗时（毫秒） |
| `full_log` | `string` | 完整日志文本 |
| `from_archive` | `bool` | `true`=来自磁盘全量归档，`false`=回退至 `log_summary` |

#### `PRGraphState`（`CheckpointItem.state` 的内部结构参考）
除包含 `RunDetail` 对应的状态字段外，快照还包含以下内部控制字段：
- `raw_diff: str`（原始 Diff，限长 200KB）
- `diff_chunks: list[str]`（拆分后的审查切片）
- `test_exit_code: int | None`（最近一次沙箱退出码）
- `trimmed_logs: str`（最近一次裁剪后日志）
- `error_hashes: list[str]`（历次失败堆栈标准化 MD5 列表）
- `instruction_override: str`（人工 `revise` 或 `replay` 注入的补充指令）
- `approval_id: str | None`、`approval_decision: str | None`、`approval_feedback: str`
- `revise_count: int`（人工打回重修次数）
- `final_status: str | None`、`final_report: str`

---

## 5. SSE 实时事件流规范

服务端 `EventBus._format_sse()` 按标准 SSE 文本帧输出（注意：帧内 `data:` 直接为事件载荷 JSON，不含外层 `timestamp` 包装）：

```text
event: <SSEEventType>
data: <single-line JSON>

```

空闲心跳帧（每 15 秒）：
```text
: keep-alive

```

### 5.1 `node_state`
每个状态机节点开始、完成、失败或挂起时推送。

| 字段 | 类型 | 出现时机 | 说明 |
| :--- | :--- | :--- | :--- |
| `node` | `string` | 必有 | 5 节点 ID 之一 |
| `status` | `string` | 必有 | `"running" \| "completed" \| "failed" \| "waiting"` |
| `retry` | `int` | 必有 | 当前重试轮次 |
| `summary` | `string` | 必有 | 面向用户的节点执行摘要 |
| `token_used` | `int` | `diff_planner` / `code_reviewer` / `self_healing_fixer` 完成时 | 累计 Token 消耗 |
| `cache_hit` | `bool` | `diff_planner` 完成时 | 是否命中 Diff/AST 缓存 |
| `chunks_reviewed` | `int` | `code_reviewer` 完成时 | 并发审查切片数 |
| `exit_code` | `int` | `sandbox_runner` 结束时 | 单测退出码 |
| `patch_applied` | `bool` | `hitl_gate` 终态时 | 补丁是否已落盘 |
| `applied_files` | `list[string]` | `hitl_gate` 终态时 | 已落盘修改文件列表 |

示例：
```text
event: node_state
data: {"node": "sandbox_runner", "status": "completed", "retry": 1, "exit_code": 0, "summary": "单测全部通过（exit=0, 812ms）"}
```

### 5.2 `sandbox_log`
沙箱执行期间实时逐行推送终端日志。

| 字段 | 类型 | 说明 |
| :--- | :--- | :--- |
| `line` | `string` | 单行输出内容 |
| `level` | `string` | `"info"` 或 `"error"` |
| `retry` | `int` | 所属沙箱回归轮次（`0` 为基线执行） |

示例：
```text
event: sandbox_log
data: {"line": "FAILED test_auth.py::test_token_expired_at_exact_boundary - assert False is True", "level": "error", "retry": 0}
```

### 5.3 `hitl_interrupt`
`hitl_gate` 创建待审批记录并调用 LangGraph `interrupt()` 挂起前推送（同一 `approval_id` 幂等，resume 唤醒不会重复推送）。

| 字段 | 类型 | 说明 |
| :--- | :--- | :--- |
| `approval_id` | `string` | 本次审批单唯一 ID |
| `patch_diff` | `string` | 待审补丁文本 |
| `summary` | `string` | 修复摘要或熔断接管原因 |
| `issues_count` | `int` | 审查问题数 |
| `circuit_breaker_reason` | `string \| null` | 若为熔断降级人工接管，附带熔断原因 |

示例：
```text
event: hitl_interrupt
data: {"approval_id": "apr_8e7d6c_1_0", "patch_diff": "--- a/auth.py\n+++ b/auth.py\n...", "summary": "第 1 轮自愈：修复 JWT 过期边界...", "issues_count": 2, "circuit_breaker_reason": null}
```

### 5.4 `run_finished`
状态机到达终态或捕获未预期异常时推送，服务端随后关闭该 SSE 连接。

| 字段 | 类型 | 出现时机 | 说明 |
| :--- | :--- | :--- | :--- |
| `status` | `RunStatus` | 必有 | `"completed" \| "rejected" \| "circuit_broken" \| "failed"` |
| `final_report` | `string` | 必有 | 最终汇总报告或异常原因 |
| `token_used` | `int` | 正常终态时 | 最终累计 Token 消耗 |
| `retry_count` | `int` | 正常终态时 | 最终自愈重试轮数 |

示例：
```text
event: run_finished
data: {"status": "completed", "final_report": "补丁已获人工批准（apr_8e7d6c_1_0），重试 1 轮，Token 消耗 2050。", "token_used": 2050, "retry_count": 1}
```


---

## 6. 运行时 LLM 设置接口（热切换）

用于在运行时查看、更新并测试 LLM 配置，无需重启 FastAPI 服务；配置原子持久化至 `database_path` 同级目录下的 `llm_settings.json`（已被 `.gitignore` 忽略）。

### 6.1 `GET /api/v1/settings/llm`

返回当前生效的 LLM 配置（**不返回明文 API Key**）。

| 字段 | 类型 | 说明 |
| :--- | :--- | :--- |
| `provider` | `"mock" \| "openai_compatible"` | 当前运行引擎 |
| `base_url` | `string` | OpenAI 兼容端点地址 |
| `model` | `string` | 模型名称 |
| `has_api_key` | `bool` | 是否已配置 API Key |
| `api_key_masked` | `string` | 脱敏预览（如 `sk-****9876`），未配置为空串 |
| `source` | `"env" \| "saved"` | 配置来源（环境变量/默认值或已保存文件） |

### 6.2 `PUT /api/v1/settings/llm`

校验并热切换运行中的 `LLMClient`（`/health` 亦会同步反映最新 `llm_provider` 与 `llm_model`）。

| 字段 | 类型 | 说明 |
| :--- | :--- | :--- |
| `provider` | `"mock" \| "openai_compatible"` | 必填 |
| `base_url` | `string` | 仅允许 `http://` 或 `https://` 合法地址 |
| `model` | `string` | 必填 |
| `api_key` | `string \| null` | 留空或省略则保留已保存密钥 |
| `clear_api_key` | `bool` | 显式清除已保存密钥（默认 `false`） |

说明：当 `provider="openai_compatible"` 且为非回环地址（非 `localhost` / `127.0.0.1` / `::1`）时，若有效密钥为空则返回 `400`。

### 6.3 `POST /api/v1/settings/llm/test`

向 `{base_url}/chat/completions` 发送极小请求（`max_tokens: 1`）测试连通性。安全策略：仅当请求中的 `base_url` 与当前已保存配置**同源（协议 + 主机 + 端口一致）**时，留空的 `api_key` 才会复用已保存密钥；跨域名测试必须显式传入新密钥（防止已存 Key 外泄），且拦截链路本地/云元数据 SSRF 地址。

响应字段：`ok: bool`、`latency_ms: int`、`model: string`、`message: string`（错误信息不会回显 API Key）。


### 6.4 `GET /api/v1/settings/sandbox`

返回当前生效的沙箱配置、本机 Docker 在线状态及内置 Linux 发行版预设（`debian` / `alpine` / `ubuntu`）在本地的构建状态。

| 字段 | 类型 | 说明 |
| :--- | :--- | :--- |
| `mode` | `"mock" \| "local" \| "docker"` | 当前执行模式 |
| `preset` | `"debian" \| "alpine" \| "ubuntu" \| "custom"` | 当前选中预设 |
| `image` | `string` | 生效的镜像标签 |
| `custom_image` | `string` | 自定义镜像标签（非 `custom` 为空串） |
| `docker_available` | `bool` | 本机 Docker 引擎是否在线 |
| `docker_version` | `string \| null` | Docker 版本号 |
| `docker_error` | `string \| null` | Docker 不可用时的提示文本 |
| `presets` | `SandboxPresetInfo[]` | 内置预设列表（含 `installed`、`dockerfile` 与 `build_cmd`） |
| `source` | `"env" \| "saved"` | 配置来源 |

### 6.5 `PUT /api/v1/settings/sandbox`

校验并热切换运行中的 `SandboxRunner`（原子持久化至 `database_path` 同级目录下的 `sandbox_settings.json`，已被 `.gitignore` 忽略；`/health` 同步反映最新 `sandbox_mode` 与 `sandbox_image`）。

请求字段：`mode`、`preset`、`custom_image`（仅 `preset="custom"` 时使用，校验标准 Docker 标签格式）。当 `mode="docker"` 且 Docker 离线或目标镜像未在本地构建时，返回 `400` 及具体引导提示。
