# PR Review Workbench

基于 **LangGraph 状态机**、**FastAPI + SSE**、**Docker / 本地隔离沙箱** 与 **MCP 只读工具协议** 的多 Agent 自动化 PR 审查与单测自愈工作台。

## 核心特性

- **5 节点可恢复状态机**：`diff_planner` → `code_reviewer` → `sandbox_runner` ⇄ `self_healing_fixer` → `hitl_gate`，基于 LangGraph `AsyncSqliteSaver` 持久化检查点，支持 `interrupt()` 挂起恢复与任意快照分支重跑（`@replay`）。
- **三重熔断与并发控制**：内置 Token 预算、最大修复轮数与并发审查上限控制；支持触发熔断后降级交由人工接管。
- **隔离沙箱与安全校验**：支持 `mock`、`local`（临时副本真跑 `pytest`）与 `docker`（无公网、只读根文件系统、受限 CPU/内存/PID）三种执行模式；内建禁止篡改测试文件、路径白名单防穿越及 4,000 字符头尾日志裁剪归档。
- **自定义模型与 API 密钥热切换**：内置 OpenAI 兼容客户端（DeepSeek / OpenAI / 通义千问 / Ollama 等），可在前端设置弹窗中配置并测试连接、原子热切换运行中的 `LLMClient`；接口仅回传脱敏尾号（如 `sk-****9876`），本地配置保存在已忽略的 `backend/data/llm_settings.json`。
- **极简抽屉式工作台 UI**：React 19 + Vite + Tailwind CSS v4 打造的暗色分层工作台，包含可折叠左侧任务/文件栏、居中启动页、5 步进度条、代码 Diff/源码行内问题标注/终端/测试记录视图，以及默认收起、审批时自动滑出的右侧抽屉（审批 / 垂直时间线 / 快照）。

## 目录结构

```text
pr-review-workbench/
├── API_CONTRACT.md         # 前后端通信契约（REST + SSE + LLM 设置）
├── docker-compose.yml      # 后端、Redis 与沙箱镜像构建声明
├── backend/                # FastAPI + LangGraph + SQLite/Checkpointer + Sandbox + MCP
│   ├── app/
│   │   ├── api/            # REST、SSE 流与运行时 LLM 设置端点
│   │   ├── analysis/       # Git Diff 解析与 Python AST 依赖提取
│   │   ├── graph/          # PRGraphState、5 节点、熔断路由与 Checkpointer 编排
│   │   ├── llm/            # 可插拔 LLM 客户端与热切换配置服务
│   │   ├── sandbox/        # Mock / LocalTemp / Docker 执行器与日志裁剪
│   │   ├── mcp_tools/      # 带路径白名单防穿越的只读 Git/文件 MCP Server
│   │   ├── services/       # RunManager、缓存与 SSE EventBus
│   │   └── db/             # SQLite WAL 连接与业务表仓储
│   ├── prompts/            # planner / reviewer / fixer 提示词模板
│   ├── tests/              # 单元测试、安全边界、LLM 设置与状态机集成测试
│   └── Dockerfile.sandbox  # 非 root、预装 git + pytest 的离线沙箱镜像
├── frontend/               # React 19 + Vite + Tailwind v4 + Zustand + Tauri v2 桌面端
└── evals/                  # 离线评测目录与微型演示靶场（demo_repo）
```

## 本地快速启动

### 1. 后端（默认 `mock` 模式，无需 API Key 与 Docker）

```powershell
cd backend
py -3.13 -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -e ".[dev]"
uvicorn app.main:app --reload --port 8000
```

若使用预装隔离依赖目录 `backend\.pylibs` 直接启动：

```powershell
cd backend
$env:PYTHONPATH="$PWD\.pylibs;$PWD\.pylibs\win32;$PWD\.pylibs\win32\lib;$PWD\.pylibs\Pythonwin;$PWD"
py -3.13 -m uvicorn app.main:app --reload --port 8000
```

- 健康检查：`GET http://127.0.0.1:8000/health`
- OpenAPI 文档：`http://127.0.0.1:8000/docs`

### 2. 前端工作台

```powershell
cd frontend
pnpm install
pnpm dev
```

访问 `http://127.0.0.1:5173`，顶栏支持切换：
- **实时后端**：直连本地 FastAPI（Vite 代理 `/api` 与 `/health` 到 `127.0.0.1:8000`），实时消费 SSE 并执行 LangGraph `interrupt()` 审批唤醒。
- **演示数据**：无需后端，直接在浏览器内完整演示 5 节点流转、单测失败修复回环与人工审批。

### 3. 配置真实大模型 / 沙箱

**方式一（推荐，运行时热切换）：** 点击前端顶栏右上角设置（齿轮）图标，选择「真实模型（兼容 OpenAI）」，选择预设（DeepSeek / OpenAI / 通义千问 / Ollama 本地）或填入自定义 `Base URL`、`模型名称`、`API Key`，点击「测试连接」并保存即可生效（本地回环地址可留空 Key）。

**方式二（环境变量）：** 复制 `.env.example` 为 `backend/.env` 并按需修改：
- `LLM_PROVIDER=openai_compatible`（配合 `LLM_BASE_URL`、`LLM_API_KEY`、`LLM_MODEL`）
- `SANDBOX_MODE=local`（临时隔离副本真跑 `pytest`）或 `docker`（先构建镜像：`docker build -f backend/Dockerfile.sandbox -t pr-workbench-sandbox:latest backend`）
- `REDIS_URL=redis://127.0.0.1:6379/0`（留空则使用进程内 TTL 缓存）
- `AUTO_APPLY_ON_APPROVE=true`（批准后自动将补丁写回目标仓库）
- 独立启动只读 MCP Git/文件工具服务：`py -3.13 -m app.mcp_tools.git_server --root ..`

### 4. Tauri v2 桌面端（可选）

需已安装 Rust（`rustc` / `cargo`）与 Visual Studio C++ 生成工具；前端已内置 `@tauri-apps/cli`：

```powershell
cd frontend
pnpm tauri dev                 # 开发模式（自动联动 Vite 5173）
pnpm tauri build --no-bundle   # 编译独立 Windows .exe（不下载 NSIS 安装器）
```

说明：打包后的 Tauri 窗口默认直连 `http://127.0.0.1:8000`（可通过 `VITE_API_BASE` 覆盖），后端默认 CORS 已放行 `tauri.localhost` 与 `tauri://localhost`。若 Windows 项目目录带 `Low Mandatory Level` 标签导致 `libc` 构建脚本报 `0xC0000142`，请先设置 `$env:CARGO_TARGET_DIR` 指向普通目录（如 `E:\download\software\tauri-target`）再编译。

## 验证

```powershell
# 后端自动化测试
cd backend
py -3.13 -m pytest -q

# 前端类型检查与生产构建
cd frontend
npx tsc -b && npx vite build
```

当前仓库已通过后端全量单测（`30 passed, 2 skipped`）、Docker 真容器沙箱测试（`pr-workbench-sandbox:latest`，`8 passed, 1 skipped`，仅 Redis 测试未启 Redis 跳过）、前端构建及实时后端 `mock` 模式端到端联调，并完成 Tauri v2 release `.exe` 编译（`8.32 MB`）。真实外部 LLM Key 审查与 Redis 缓存需在本地按需启动验证。
