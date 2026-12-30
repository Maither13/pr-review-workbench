# PR Review Workbench 前后端接口与数据结构契约（API_CONTRACT）

- **契约版本**：`v1.2`（对应后端 `app_version = 0.3.0`）
- **权威源码**：`backend/app/main.py`、`backend/app/api/runs.py`、`backend/app/api/settings.py`、`backend/app/api/schemas.py`、`backend/app/services/event_bus.py`、`backend/app/services/workspace_service.py`、`backend/app/graph/nodes.py`、`backend/app/graph/state.py`
- **默认本地地址**：开发模式 `http://127.0.0.1:8000`；桌面端由 Tauri IPC `get_api_base` 动态分配空闲回环端口（优先复用已有 `:8000` 后端，端口被其他程序占用时自动切换至系统空闲端口）
- **OpenAPI 自动模式**：`GET /openapi.json`（交互文档 `GET /docs`）

---

## 1. 全局协议约定

- **请求/响应编码**：除 SSE 流接口返回 `text/event-stream` 外，其余接口统一使用 `application/json; charset=utf-8`。
- **时间格式**：所有时间戳字段均为 UTC ISO-8601 字符串，末尾带 `Z`（例：`2026-12-30T07:30:00.123456Z`）。
- **持久化存储**：基于持久连接 `aiosqlite`（WAL + 写序列化锁）管理 `workflow_runs`、`checkpoints`、`sandbox_executions`、`hitl_approvals`、`run_events` 五张表；Windows 下 `llm_settings.json` 中的 `api_key` 与 `github_token` 默认经 Windows DPAPI 加密落盘。
- **错误响应格式**：
  - 业务/鉴权错误（FastAPI `HTTPException`）：`{"detail": "<error message>"}`
  - 参数校验失败（FastAPI `422 Unprocessable Entity`）：标准 Pydantic 校验错误数组 `{"detail": [...]}`
  - 引擎未就绪：`503 Service Unavailable`（`Workflow engine is not initialized.`）

---

## 2. 后端端点总览（22 个接口组合 / 17 个独立 Path）

| # | Method | Path | 成功状态码 | 响应模型 / 类型 | 核心职责 |
| :-: | :--- | :--- | :-: | :--- | :--- |
| 1 | `GET` | `/health` | `200` | `dict[str, str]` | 健康检查、`version` 与当前 LLM / Sandbox 模式及镜像确认 |
| 2 | `POST` | `/api/v1/runs` | `201` | `RunSummary` | 校验多根目录工作区白名单并创建 PR 审查任务（支持 `diff_spec` / `github_pr_url` / `test_command`） |
| 3 | `GET` | `/api/v1/runs` | `200` | `list[RunSummary]` | 分页、状态筛选与关键字搜索历史任务（`limit` / `offset` / `status` / `q`） |
| 4 | `GET` | `/api/v1/runs/{thread_id}` | `200` | `RunDetail` | 获取单次任务全量聚合状态、问题列表、补丁与执行记录 |
| 5 | `POST` | `/api/v1/runs/{thread_id}/cancel` | `200` | `CancelRunResponse` | 中止运行中或待审批任务并即时清理沙箱子进程/容器 |
| 6 | `DELETE` | `/api/v1/runs/{thread_id}` | `200` | `DeleteRunResponse` | 删除任务、事件流、快照记录及关联沙箱归档日志文件 |
| 7 | `GET` | `/api/v1/runs/{thread_id}/stream` | `200` | `text/event-stream` | 订阅持久化 SSE 事件流（带 `id: <seq>`，支持 `Last-Event-ID` / `after_seq` 增量重放） |
| 8 | `POST` | `/api/v1/runs/{thread_id}/approve` | `200` | `ApprovalResponse` | 提交人工审批决策（批准 / 打回重修 / 驳回；可选 `apply_patch` 与 `post_github_review`） |
| 9 | `GET` | `/api/v1/runs/{thread_id}/checkpoints` | `200` | `CheckpointListResponse` | 按时间顺序获取状态机不可变快照链表 |
| 10 | `POST` | `/api/v1/runs/{thread_id}/replay` | `201` | `ReplayRunResponse` | 基于历史 `checkpoint_id` 时间旅行分支重跑 |
| 11 | `GET` | `/api/v1/runs/{thread_id}/diff` | `200` | `RunDiffResponse` | 获取原始 PR Diff（`raw_diff`）与当前自愈补丁（`proposed_patch`） |
| 12 | `GET` | `/api/v1/runs/{thread_id}/files` | `200` | `RepoFileResponse` | 按路径白名单只读获取目标仓库源码文件（`max_lines` 默认 `2000`，拦截路径穿越） |
| 13 | `GET` | `/api/v1/runs/{thread_id}/executions/{exec_id}/log` | `200` | `ExecutionLogResponse` | 获取单次沙箱执行的完整归档日志（突破 4,000 字符截断） |
| 14 | `GET` | `/api/v1/settings/llm` | `200` | `LLMSettingsResponse` | 读取当前生效 LLM 配置、GitHub Token 脱敏尾号及加密状态 |
| 15 | `PUT` | `/api/v1/settings/llm` | `200` | `LLMSettingsResponse` | 校验并热切换 LLM 引擎、模型、API Key 与可选 GitHub Token |
| 16 | `POST` | `/api/v1/settings/llm/test` | `200` | `LLMTestResponse` | 测试指定 LLM 端点连通性（跨域名禁止复用已存密钥） |
| 17 | `GET` | `/api/v1/settings/sandbox` | `200` | `SandboxSettingsResponse` | 读取沙箱模式、依赖缓存开关、Docker 状态与 Linux 发行版预设 |
| 18 | `PUT` | `/api/v1/settings/sandbox` | `200` | `SandboxSettingsResponse` | 校验并热切换沙箱模式、容器镜像与依赖镜像缓存开关 |
| 19 | `GET` | `/api/v1/settings/workspaces` | `200` | `WorkspaceListResponse` | 列出默认工作区与用户已授权的本机外部仓库根目录 |
| 20 | `POST` | `/api/v1/settings/workspaces` | `200` | `WorkspaceListResponse` | 将本机已有目录加入授权白名单（持久化至 `data/workspaces.json`） |
| 21 | `DELETE` | `/api/v1/settings/workspaces` | `200` | `WorkspaceListResponse` | 从授权白名单移除指定外部工作区（`?path=...`，默认根目录不可移除） |
| 22 | `POST` | `/api/v1/demo/reset` | `200` | `DemoResetResponse` | 将 `evals/demo_repo` 一键还原为初始含缺陷基线，便于反复演示自愈闭环 |

---

## 3. 核心端点说明

### 3.1 `GET /health`

```json
{
  "status": "ok",
  "version": "0.3.0",
  "llm_provider": "openai_compatible",
  "llm_model": "deepseek-chat",
  "sandbox_mode": "local",
  "sandbox_image": "pr-workbench-sandbox:latest"
}
```

### 3.2 `POST /api/v1/runs`

- **Request Body (`CreateRunRequest`)**
```json
{
  "repo_path": "evals/demo_repo",
  "pr_id": "PR-42",
  "diff_spec": "",
  "github_pr_url": "",
  "test_command": "",
  "token_budget": 12000,
  "max_retries": 3
}
```
- `repo_path`：支持默认 `WORKSPACE_ROOT` 相对路径，或经 `POST /api/v1/settings/workspaces` 授权的本机绝对目录；未授权路径返回 `403`，目录不存在返回 `404`。
- `diff_spec`：可选，支持 `working_tree`、`staged` 或合法 Git 范围如 `main..HEAD` / `HEAD~2..HEAD`（拒绝 `-` 前缀参数与 Shell 元字符）。
- `github_pr_url`：可选，形如 `https://github.com/<owner>/<repo>/pull/<number>`；填入后 `diff_planner` 通过 GitHub REST API 拉取真实 PR Diff（可结合 `repo_path="remote"` 进行纯远端静态审查）。
- `test_command`：可选，白名单测试命令（允许 `pytest`/`python`/`npm`/`pnpm`/`yarn`/`npx`/`vitest`/`jest`/`go`/`cargo`，拒绝 Shell 元字符与 `..`）；留空时按仓库特征自动识别 Python / Node / Go 测试命令。

### 3.3 `GET /api/v1/runs`

- **Query Params**：
  - `limit: int = 50`（范围 `1..200`）
  - `offset: int = 0`（`>= 0`）
  - `status: RunStatus | None = None`
  - `q: string | None = None`（模糊匹配 `pr_id` / `repo_path` / `thread_id`）

### 3.4 `POST /api/v1/runs/{thread_id}/cancel` & `DELETE /api/v1/runs/{thread_id}`

- **Cancel (`200 OK`)**：`{"thread_id": "thr_...", "status": "cancelled", "message": "任务已被用户手动中止"}`。若任务正在沙箱中执行，立即触发 `CancelledError` 强杀子进程或 Docker 容器；若任务已处于终态，幂等返回当前终态。
- **Delete (`200 OK`)**：`{"thread_id": "thr_...", "deleted": true, "removed_logs": 2}`。同步清理 `workflow_runs`、`checkpoints`、`sandbox_executions`、`hitl_approvals`、`run_events`、LangGraph `checkpoints.db` 对应线程行及磁盘归档日志。

### 3.5 `GET /api/v1/runs/{thread_id}/stream`（持久化 SSE）

- **Query / Header**：支持 `Last-Event-ID: <seq>` 请求头或 `?after_seq=<seq>` 查询参数。
- **事件帧格式**：
```text
id: 14
event: node_state
data: {"node": "sandbox_runner", "status": "completed", "retry": 1, "exit_code": 0, "summary": "单测全部通过（exit=0, 812ms）"}

```
- **持久化重放**：所有事件写入 SQLite `run_events` 表，关闭并重启后端或桌面端后，订阅历史任务的 `/stream` 依然完整恢复「过程时间线」与「终端输出」；收到 `run_finished` 后关闭连接。

### 3.6 `POST /api/v1/runs/{thread_id}/approve`

- **Request Body (`ApprovalRequest`)**
```json
{
  "approval_id": "apr_8e7d6c_1_0",
  "decision": "approve",
  "feedback": "最小改动且单测通过",
  "apply_patch": false,
  "post_github_review": false
}
```
- `post_github_review`：默认 `false`；仅当本次任务设置了 `github_pr_url`、用户显式勾选且配置了 GitHub Token 时，审批通过后才向 GitHub Reviews API 发表审查评论，并将结果写入 `RunDetail.github_review_posted` 与 `github_review_url`。

### 3.7 `GET /api/v1/runs/{thread_id}/files`

- **Query Params**：`path`（必填，相对路径，拒绝绝对路径与 `..`）、`max_lines`（默认 `2000`，范围 `1..5000`）。

### 3.8 工作区白名单与演示重置端点

- `GET /api/v1/settings/workspaces` → `{ "default_root": "...", "workspaces": [{ "path": "...", "label": "...", "is_default": true, "is_git": true, "exists": true }] }`
- `POST /api/v1/settings/workspaces` → Body `{"path": "D:\\Projects\\my-repo"}`
- `DELETE /api/v1/settings/workspaces?path=D%3A%5CProjects%5Cmy-repo`
- `POST /api/v1/demo/reset` → `{ "repo_path": "evals/demo_repo", "restored_files": ["auth.py", "test_auth.py"], "message": "..." }`

---

## 4. 关键枚举与新增数据结构

| 类型名 | 可选取值 / 新增字段 |
| :--- | :--- |
| `RunStatus` | `"queued"` \| `"running"` \| `"awaiting_approval"` \| `"completed"` \| `"rejected"` \| `"circuit_broken"` \| `"cancelled"` \| `"failed"` |
| `RiskLevel` | `"high"` \| `"medium"` \| `"low"`（`diff_parser` 仅对 `+` 新增行执行安全关键词词边界匹配，分块按 `@@ ... @@` Hunk 对齐） |
| `ApprovalDecision` | `"approve"` \| `"reject"` \| `"revise"` |
| `SSEEventType` | `"node_state"` \| `"sandbox_log"` \| `"hitl_interrupt"` \| `"run_finished"` |
| `RunDetail` 新增字段 | `diff_spec`, `github_pr_url`, `test_command`, `github_review_posted`, `github_review_url` |
| `LLMSettingsResponse` 新增字段 | `has_github_token`, `github_token_masked`, `secrets_encrypted`（Windows DPAPI 时为 `true`） |
| `LLMSettingsUpdateRequest` 新增字段 | `github_token`, `clear_github_token` |
| `SandboxSettingsResponse` / `UpdateRequest` 新增字段 | `auto_build_deps_image: bool`（默认 `false`；开启后 Docker 模式为含 `requirements.txt` / `pyproject.toml` 的仓库构建并缓存 `prwb-deps:<sha12>` 依赖镜像，测试阶段仍保持断网只读隔离） |

---

## 5. 桌面端 Tauri v2 IPC 契约

| Command / Permission | 签名与说明 |
| :--- | :--- |
| `get_api_base` | Tauri IPC 命令，返回当前 Sidecar 实际监听地址（如 `http://127.0.0.1:8000` 或动态空闲端口 `http://127.0.0.1:<port>`）；前端在启动健康探测前调用 `initApiBase()` |
| `dialog:allow-open` | `tauri-plugin-dialog` 权限，仅用于「新建审查」表单中选择本机目录并调用 `POST /api/v1/settings/workspaces` 授权 |
