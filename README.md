<div align="center">

# PR Review Workbench

**多 Agent 自动化 PR 审查、隔离沙箱自愈与人工审批工作台**

LangGraph 状态机 · FastAPI + SSE · Docker 零信任沙箱 · MCP 只读工具 · React 19 & Tauri v2 桌面端

<p>
  <img alt="Python 3.13" src="https://img.shields.io/badge/Python-3.13-18181b?style=flat-square&logo=python&logoColor=e4e4e7" />
  <img alt="FastAPI" src="https://img.shields.io/badge/FastAPI-SSE-18181b?style=flat-square&logo=fastapi&logoColor=34d399" />
  <img alt="LangGraph" src="https://img.shields.io/badge/LangGraph-Checkpointer-18181b?style=flat-square" />
  <img alt="React 19" src="https://img.shields.io/badge/React-19-18181b?style=flat-square&logo=react&logoColor=e4e4e7" />
  <img alt="Tauri v2" src="https://img.shields.io/badge/Tauri-v2-18181b?style=flat-square&logo=tauri&logoColor=fbbf24" />
  <img alt="Docker Sandbox" src="https://img.shields.io/badge/Sandbox-Docker-18181b?style=flat-square&logo=docker&logoColor=e4e4e7" />
  <img alt="Pytest" src="https://img.shields.io/badge/Tests-33%20passed-064e3b?style=flat-square" />
</p>

[界面预览](#界面预览) · [架构流程](#架构流程) · [核心工程实现](#核心工程实现) · [快速开始](#快速开始) · [验证状态](#验证状态)

<br />

<img src="docs/screenshots/workbench-approval.png" alt="PR Review Workbench 主界面与自动滑出的审批抽屉" width="100%" />

</div>

---

## 界面预览

<table>
  <tr>
    <td width="50%" valign="top">
      <img src="docs/screenshots/workbench-source.png" alt="收起抽屉后的全宽源码视图与风险标注" width="100%" />
      <p align="center"><sub><b>全宽源码视图</b> · 抽屉收起后展开代码视野，行内标注按风险等级着色，顶部保留待审批提醒条</sub></p>
    </td>
    <td width="50%" valign="top">
      <img src="docs/screenshots/workbench-timeline.png" alt="右侧抽屉中的垂直过程时间线" width="100%" />
      <p align="center"><sub><b>过程时间线</b> · 抽屉内串联 SSE 实时节点状态、单测耗时与修复轮次</sub></p>
    </td>
  </tr>
  <tr>
    <td colspan="2" align="center" valign="top">
      <img src="docs/screenshots/workbench-settings.png" alt="模型与 API 密钥热切换设置弹窗" width="76%" />
      <p align="center"><sub><b>模型与 API 密钥热切换</b> · 原生 <code>&lt;dialog&gt;</code> 弹窗，预设 DeepSeek / OpenAI / 通义千问 / Ollama，支持测试连接且仅回传脱敏尾号</sub></p>
    </td>
  </tr>
</table>

---

## 架构流程

后端基于 LangGraph 编排 5 节点可恢复状态机，状态经 `AsyncSqliteSaver` 持久化为检查点；执行过程中通过 FastAPI SSE 向前端（Web / Tauri v2 桌面端）实时推送节点状态、沙箱日志与人工审批中断。

```mermaid
flowchart LR
  subgraph Workflow["LangGraph 5 节点状态机（SQLite Checkpointer）"]
    direction LR
    P["diff_planner<br/>Diff + AST 解析"] --> R["code_reviewer<br/>并发审查"]
    R --> S["sandbox_runner<br/>隔离跑 pytest"]
    S -- "失败且未超限" --> F["self_healing_fixer<br/>生成最小补丁"]
    F -- "应用补丁重测" --> S
    S -- "通过 / 触发熔断" --> H["hitl_gate<br/>interrupt() 人工审批"]
    H -- "打回重修" --> F
  end

  MCP["只读 MCP Server<br/>路径白名单防穿越"] -.-> P
  MCP -.-> R
  H -- "SSE / REST" --> UI["React 19 + Tailwind v4<br/>Tauri v2 抽屉式工作台"]
  UI -- "approve / revise / reject" --> H
```

---

## 核心工程实现

| 模块 | 实现要点 |
| :--- | :--- |
| **可恢复状态机与时间旅行** | `AsyncSqliteSaver` 持久化检查点，支持 `interrupt()` 挂起唤醒、打回重修及从任意历史快照创建 `@replay` 分支任务 |
| **三重熔断与并发控制** | 内置 Token 预算、最大修复轮数与并发审查上限控制；触发熔断后自动降级交由人工接管 |
| **零信任隔离沙箱** | 支持 `mock`、`local`（临时副本真跑 `pytest`）与 `docker`（无公网、只读根文件系统、受限 CPU/内存/PID）三种模式 |
| **安全边界与日志归档** | 内建禁止篡改测试文件校验、MCP 路径白名单防穿越，以及 4,000 字符头尾日志裁剪与全量归档查询 |
| **LLM 与沙箱热切换** | OpenAI 兼容客户端（脱敏尾号、原子写入 `backend/data/llm_settings.json`）与沙箱模式 / Linux 发行版预设（Debian Slim / Alpine / Ubuntu 24.04 / 自定义本地镜像）均支持免重启热切换 |
| **极简抽屉式桌面工作台** | 分层暗色 UI、可折叠左侧栏、居中启动页、5 步进度条与默认收起的右侧抽屉（审批 / 时间线 / 快照）；已编译 Tauri v2 独立 `.exe`（`8.32 MB`） |

---

## 快速开始

### 仅体验前端（无需后端与 API Key）

```powershell
cd frontend
pnpm install
pnpm dev
```

打开 `http://127.0.0.1:5173`，未检测到后端时会自动切至**演示数据**模式，可在浏览器内体验完整 5 节点流转与审批。

### 完整前后端联调（默认 `mock` 模式，无需 Key 与 Docker）

```powershell
# 终端 1：启动 FastAPI 后端
cd backend
py -3.13 -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -e ".[dev]"
uvicorn app.main:app --reload --port 8000

# 终端 2：启动前端（Vite 已代理 /api 与 /health 到 127.0.0.1:8000）
cd frontend
pnpm dev
```

> 若使用预装的隔离依赖目录 `backend\.pylibs`，可设置 `$env:PYTHONPATH="$PWD\.pylibs;$PWD\.pylibs\win32;$PWD\.pylibs\win32\lib;$PWD\.pylibs\Pythonwin;$PWD"` 后执行 `py -3.13 -m uvicorn app.main:app --reload --port 8000`。  
> 接口文档见 [API_CONTRACT.md](API_CONTRACT.md) 与 `http://127.0.0.1:8000/docs`。

### 接入真实大模型 / Docker 沙箱 / Tauri 桌面端

- **真实大模型（推荐热切换）**：点击前端顶栏右上角齿轮图标 → 选择「真实模型（兼容 OpenAI）」→ 选预设或填 `Base URL` / `模型名称` / `API Key` →「测试连接」并保存（本地回环地址如 Ollama 可留空 Key）。
- **环境变量方式**：复制 `.env.example` 为 `backend/.env`，配置 `LLM_PROVIDER=openai_compatible`、`SANDBOX_MODE=local|docker`、`REDIS_URL`、`AUTO_APPLY_ON_APPROVE=true`。
- **Docker 沙箱镜像**：`docker build -f backend/Dockerfile.sandbox -t pr-workbench-sandbox:latest backend`
- **Tauri v2 桌面端**：在 `frontend/` 下执行 `pnpm tauri dev` 或 `pnpm tauri build --no-bundle`（若 Windows 目录带 `Low Mandatory Level` 标签导致 `libc` 编译脚本报 `0xC0000142`，请先设置 `$env:CARGO_TARGET_DIR` 指向普通目录）。
- **独立启动只读 MCP 服务**：`py -3.13 -m app.mcp_tools.git_server --root ..`

<details>
<summary><b>展开查看目录结构</b></summary>

```text
pr-review-workbench/
├── API_CONTRACT.md         # 前后端通信契约（REST + SSE + LLM 设置）
├── docker-compose.yml      # 后端、Redis 与沙箱镜像构建声明
├── docs/screenshots/       # README 展示截图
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
├── frontend/               # React 19 + Vite + Tailwind v4 + Zustand + Tauri v2
└── evals/                  # 离线评测目录与微型演示靶场（demo_repo）
```

</details>

---

## 验证状态

| 检查项 | 命令 | 结果 |
| :--- | :--- | :--- |
| 后端全量单测 | `py -3.13 -m pytest -q` | `33 passed, 2 skipped` |
| 真实 DeepSeek + `local` 沙箱 | `deepseek-chat` + 临时副本真跑 `git apply` / `pytest` | 通过（`1` 轮修复，`3 passed`） |
| Docker 真容器沙箱 | `py -3.13 -m pytest -v tests/test_sandbox_runners.py tests/test_real_infra_and_apply.py` | `8 passed, 1 skipped`（含真容器端到端通过） |
| 前端类型检查与构建 | `npx tsc -b && npx vite build` | 通过 |
| Tauri v2 release 编译 | `pnpm tauri build --no-bundle` | 通过（`8.32 MB` 独立 `.exe`） |
| 实时后端联调 | `mock` 引擎 + SSE + 审批挂起/恢复 | 通过 |

<sub>注：Redis 缓存测试（上述 skipped 项）及 Alpine / Ubuntu 预设镜像的 `docker build` 需在本地按需启动/构建验证。</sub>
