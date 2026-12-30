<div align="center">

# PR Review Workbench

**多 Agent 自动化 PR 审查、零信任沙箱自愈与人工审批桌面工作台**

LangGraph 状态机 · FastAPI + 持久化 SSE · Docker 零信任沙箱 · MCP 只读工具调用 · React 19 & Tauri v2 一体化桌面端

<p>
  <img alt="Version 0.3.0" src="https://img.shields.io/badge/Version-0.3.0-18181b?style=flat-square" />
  <img alt="Python 3.11+" src="https://img.shields.io/badge/Python-3.11%2B%20(3.13)-18181b?style=flat-square&logo=python&logoColor=e4e4e7" />
  <img alt="FastAPI" src="https://img.shields.io/badge/FastAPI-aiosqlite%20%2B%20SSE-18181b?style=flat-square&logo=fastapi&logoColor=34d399" />
  <img alt="LangGraph" src="https://img.shields.io/badge/LangGraph-SQLite%20Checkpointer-18181b?style=flat-square" />
  <img alt="React 19" src="https://img.shields.io/badge/React%2019-Shiki%20%2B%20Tailwind%20v4-18181b?style=flat-square&logo=react&logoColor=e4e4e7" />
  <img alt="Tauri v2" src="https://img.shields.io/badge/Tauri%20v2---onedir%20Sidecar-18181b?style=flat-square&logo=tauri&logoColor=fbbf24" />
  <img alt="Pytest" src="https://img.shields.io/badge/Pytest-54%20passed-065f46?style=flat-square" />
  <img alt="Vitest" src="https://img.shields.io/badge/Vitest-7%20passed-065f46?style=flat-square" />
  <img alt="Eval Pass Rate" src="https://img.shields.io/badge/Eval%20(18%20bugs)-94.4%25%20(%2B11.1pp)-1d4ed8?style=flat-square" />
  <a href="https://github.com/Maither13/pr-review-workbench/actions/workflows/ci.yml"><img alt="CI" src="https://github.com/Maither13/pr-review-workbench/actions/workflows/ci.yml/badge.svg" /></a>
</p>

[界面预览](#界面预览) · [架构设计](#架构设计) · [离线评测基准](#离线评测基准) · [工程与安全治理](#工程与安全治理) · [快速开始](#快速开始) · [验证状态](#验证状态)

<br />

<img src="docs/screenshots/workbench-approval.png" alt="PR Review Workbench 主界面、行内代码高亮与自动滑出的审批抽屉" width="100%" />

</div>

---

## 为什么做这个项目

单纯把 Git Diff 丢给大模型做 Code Review 往往停留在“纸面建议”——误报多、无法验证补丁能不能过单测、也没有人工审批与安全边界。**PR Review Workbench (`v0.3.0`)** 把代码审查做成了可验证、可恢复、可量化的工程闭环：

- **可恢复编排与持久化事件流**：基于 LangGraph 5 节点状态机 + `AsyncSqliteSaver` + 持久连接 `aiosqlite`，所有节点状态与终端日志写入 `run_events` 表（支持 `Last-Event-ID` 增量重放，重启软件后历史任务时间线与终端输出完整保留）；支持任务中止（`cancel`）、删除（`delete`）、搜索筛选、`interrupt()` 人工审批与 `@replay` 分支重跑。
- **高可靠自愈智能链路**：Fixer 注入历史失败反思上下文（`repair_history`），优先输出结构化 Search/Replace `edits` 并由服务端 `difflib` 编译为零漂移 Unified Diff；Reviewer 与 Fixer 接入有界只读 MCP 工具调用循环（`read_repo_file` / `search_symbol` / `get_git_status`，单轮上限 4 次）支持跨文件定义溯源；支持真实 Git `diff_spec` 与 GitHub PR 链接拉取及审批后可选回写 PR 评论。
- **零信任多语言沙箱与开箱即用桌面端**：自动识别 Python (`pytest`) / Node (`pnpm`/`npm test`) / Go (`go test ./...`) 及白名单自定义命令；Docker 模式支持可选两阶段依赖镜像缓存（`prwb-deps:<sha>`），测试阶段仍严格断网只读隔离。Tauri v2 桌面端采用 PyInstaller `--onedir` Sidecar（彻底告别每次跑单测解压 32 MB 与 `%TEMP%\_MEI*` 残留）、动态空闲端口分配 IPC 与原生文件夹选择器，并支持 Windows DPAPI 密钥加密与一键还原演示仓库。

---

## 界面预览

<table>
  <tr>
    <td width="50%" valign="top">
      <img src="docs/screenshots/workbench-source.png" alt="收起抽屉后的全宽源码视图与风险标注" width="100%" />
      <p align="center"><sub><b>全宽源码视图</b> · 抽屉收起释放代码视野，支持 Shiki 语法高亮、大文件虚拟滚动与按风险等级行内标注</sub></p>
    </td>
    <td width="50%" valign="top">
      <img src="docs/screenshots/workbench-timeline.png" alt="右侧抽屉中的实时 SSE 过程时间线" width="100%" />
      <p align="center"><sub><b>持久化过程时间线</b> · 串联 SSE 节点跃迁、沙箱耗时与自愈轮次，重启应用后历史时间线与终端输出不丢失</sub></p>
    </td>
  </tr>
  <tr>
    <td width="50%" valign="top">
      <img src="docs/screenshots/workbench-settings.png" alt="模型与 API 密钥热切换设置弹窗" width="100%" />
      <p align="center"><sub><b>模型与密钥热切换</b> · 支持 DeepSeek / OpenAI / 通义千问 / Ollama 本地与可选 GitHub Token，Windows 下经 DPAPI 加密持久化</sub></p>
    </td>
    <td width="50%" valign="top">
      <img src="docs/screenshots/workbench-sandbox.png" alt="沙箱模式与 Docker Linux 发行版预设切换" width="100%" />
      <p align="center"><sub><b>沙箱环境热切换</b> · 一键切换模拟 / 本地副本 / Docker 容器，支持 Debian / Alpine / Ubuntu 预设与可选依赖镜像缓存</sub></p>
    </td>
  </tr>
</table>

---

## 架构设计

```mermaid
flowchart LR
  subgraph Workflow["LangGraph 5 节点状态机（AsyncSqliteSaver + aiosqlite）"]
    direction LR
    P["diff_planner<br/>Git diff_spec / GitHub PR<br/>+ Hunk 分块 + AST"] --> R["code_reviewer<br/>并发切片 + 只读 MCP 工具"]
    R --> S["sandbox_runner<br/>多语言隔离测试 + 日志裁剪"]
    S -- "失败且未熔断" --> F["self_healing_fixer<br/>repair_history 反思<br/>+ Search/Replace difflib"]
    F -- "防篡改校验后重测" --> S
    S -- "通过 / 触发三重熔断" --> H["hitl_gate<br/>interrupt() 人工审批<br/>可选落盘 / 回写 PR 评论"]
    H -- "revise 打回重修" --> F
  end

  MCP["多根目录白名单 SafeRepoToolBox<br/>禁 --no-index / 绝对越权 / 路径穿越"] -.-> P
  MCP -.-> R
  MCP -.-> F
  GUARD["补丁防篡改防线<br/>拦截测试文件 / 重命名 / pytest 配置"] -.-> F
  GUARD -.-> S
  H -- "持久化 SSE (run_events) / REST" --> UI["React 19 + Zustand Slices<br/>Shiki / Split Diff / Virtual Scroll<br/>Tauri v2 + --onedir Sidecar"]
  UI -- "approve / revise / reject / cancel" --> H
```

---

## 离线评测基准

我们在 [`evals/dataset/`](evals/dataset/) 构建了 **18 条真实工程 Python 缺陷样本**（覆盖鉴权边界、LRU 缓存、滑动窗口限流、SemVer、RFC 4180 CSV、RBAC 拒绝优先、指数退避、十进制计费精度、路径穿越前缀碰撞、Webhook HMAC 防重放、区间合并、分页、深拷贝合并、DAG 环检测、Cron 展开、日志脱敏、熔断器状态机、SQL LIKE 转义），并通过 [`evals/run_eval.py`](evals/run_eval.py) 在真实 **`deepseek-chat`** 上执行 `v0.3.0` 对比实测（完整明细见 [`evals/EVAL_REPORT.md`](evals/EVAL_REPORT.md)）：

| 评测维度 | 单次 LLM 直接修复（无沙箱反馈） | 多 Agent 沙箱自愈闭环（Workbench `v0.3.0`） | 实测收益 |
| :--- | :---: | :---: | :---: |
| **单测通过率（18 样本）** | `15 / 18` (**83.3%**) | `17 / 18` (**94.4%**) | **+11.1 pp**（较 `v0.2.0` 的 `88.9%` 提升 **+5.5 pp**） |
| **平均修复轮数（全样本 / 通过样本）** | `1.00` | `1.22` / `1.12` | 失败自动反思回流 |
| **单样本平均 Token 消耗** | `2,700` | `3,815` | 可控预算内收敛 |
| **日志裁剪压缩（累计字符）** | — | `67,786` → `61,955`（超限样本单次 `9,903` → `4,072`） | **总计减少 8.6%（超限样本 -58.9%）** |

- **自愈挽回实证**：`09_path_jail_sanitizer` 与 `17_circuit_breaker_fsm` 在单次直接修复下均失败，接入 `repair_history` 历史反思 + 沙箱堆栈回灌后均在第 2 轮成功自愈通过。
- **结构化 Search/Replace 收益**：此前在 `v0.2.0` 中因手写 Unified Diff 上下文漂移触发停滞熔断的 `05_csv_quoted_parser`，在 `v0.3.0` 采用结构化 `edits` + `difflib` 编译后 1 轮直接通过。

---

## 工程与安全治理

| 模块 | 核心实现 |
| :--- | :--- |
| **异步持久化与事件重放** | 全链路迁移至持久连接 `aiosqlite`（WAL + 写锁）；`run_events` 持久化 SSE 帧并带递增 `id: <seq>`，支持 `Last-Event-ID` 断点续传与重启后完整历史回放；启动自动清理过期归档日志（`prune_log_archive_dir`） |
| **多根目录工作区与任务治理** | 支持通过 Tauri 原生目录选择器授权本机任意 Git 仓库（`data/workspaces.json` 白名单），未授权绝对路径一律返回 `403`；完整支持任务 `cancel`（即时终止子进程/容器）、`delete`（级联清理库表与归档日志）、分页搜索筛选与 `/api/v1/demo/reset` 一键还原 |
| **纵深安全边界** | 1）Windows DPAPI 加密持久化 `api_key` 与 `github_token`；2）MCP 只读 Git 工具禁止 `--no-index`、`-C`、非法 `diff_spec` 与路径穿越；3）补丁防篡改校验全量检查 `edits` / `diff --git` / `rename` / 测试配置文件；4）LLM 连通性测试仅同源复用已存密钥并阻断云元数据/链路本地 SSRF；5）`diff_parser` 仅对 `+` 行执行词边界安全分级并按 `@@` Hunk 对齐分块 |
| **多语言零信任沙箱** | 自动检测 Python / Node / Go 测试配置与白名单自定义命令；Docker 强制断网、`read_only`、`cap_drop=ALL`、`no-new-privileges`；支持可选两阶段依赖镜像缓存（`prwb-deps:<sha>`），仅依赖构建阶段联网、运行阶段保持离线只读 |
| **Tauri v2 `--onedir` 桌面端** | PyInstaller `--onedir` 打包至 Tauri `resources/`，运行零 `%TEMP%\_MEI*` 解压；Rust 启动优先复用 `:8000` 自有后端，端口被占用时自动分配空闲回环端口并通过 `get_api_base` IPC 通知前端，CSP 精确限定回环源 |
| **前端架构与体验打磨** | `useRunStore` 拆分为 `liveSlice` / `mockSlice` / `uiSlice`；`<1280px` 窄屏左右栏互斥、`<1080px` 右侧抽屉自动切为覆盖浮层；集成 Shiki 语法高亮、单栏/双栏对比 `DiffViewer` 与 `@tanstack/react-virtual` 大文件虚拟滚动，接入 ESLint + Vitest CI 门禁 |

---

## 快速开始

### 1. 仅体验前端（无需后端与 API Key）

```powershell
cd frontend
pnpm install
pnpm dev
```

访问 `http://127.0.0.1:5173`，未检测到本地后端时会自动切至**演示数据**模式体验完整 5 节点流转与审批。

### 2. 完整前后端联调（默认零依赖跑通）

```powershell
# 终端 1：启动 FastAPI 后端
cd backend
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -e ".[dev]"
uvicorn app.main:app --reload --port 8000

# 终端 2：启动前端（Vite 已代理 /api 与 /health 到 127.0.0.1:8000）
cd frontend
pnpm dev
```

> 若使用隔离依赖目录 `backend\.pylibs`，可先设置 `$env:PYTHONPATH="$PWD\.pylibs;$PWD\.pylibs\win32;$PWD\.pylibs\win32\lib;$PWD\.pylibs\Pythonwin;$PWD"` 再启动 `uvicorn`。  
> 完整接口规范见 [`API_CONTRACT.md`](API_CONTRACT.md)（`v1.2`）与 `http://127.0.0.1:8000/docs`。

### 3. 接入真实大模型 / GitHub PR / Docker 沙箱

- **界面热切换（推荐）**：点击顶栏右上角齿轮 →「模型与密钥」选预设（DeepSeek / OpenAI / 通义千问 / Ollama 本地）并测试保存；可按需配置可选 GitHub Token 用于私有 PR 拉取与审批后回写评论。
- **审查本机任意仓库或远端 PR**：在「新建审查」中点击「选择本机目录」授权任意本地 Git 仓库，或在「高级选项」指定 `diff_spec`（如 `working_tree` / `main..HEAD`）、GitHub PR 链接或自定义测试命令。
- **Docker 沙箱镜像**：
  ```powershell
  docker build -f backend/Dockerfile.sandbox -t pr-workbench-sandbox:latest backend
  # 可选发行版：backend/Dockerfile.sandbox.alpine | backend/Dockerfile.sandbox.ubuntu
  ```
- **独立只读 MCP 服务**：`python -m app.mcp_tools.git_server --root ..`

### 4. 一键构建 Tauri v2 + `--onedir` 绿色便携版 / 安装包（Windows）

```powershell
# 1. 构建 PyInstaller --onedir Sidecar（输出到 frontend/src-tauri/sidecar/pr-review-backend/）
powershell -ExecutionPolicy Bypass -File .\scripts\build_sidecar.ps1

# 2a. 推荐：构建零注册表绿色便携版与 ZIP（所有数据与 WebView2 缓存就近保存在软件目录内，删除文件夹即彻底卸载）
powershell -ExecutionPolicy Bypass -File .\scripts\build_portable.ps1

# 2b. 或构建传统 Tauri v2 NSIS 安装包
cd frontend
pnpm tauri build
```

> 若 Windows 目录带 `Low Mandatory Level` 标签导致 Rust 编译脚本报 `0xC0000142`，请先设置 `$env:CARGO_TARGET_DIR` 指向普通本地目录。

### 5. 运行 18 条离线评测集

```powershell
# 基线校验（零 API 消耗，确认 18/18 均稳定失败）
python evals/run_eval.py --mode dry-check

# 真实模型对比评测（自动读取 backend/data/llm_settings.json 或 LLM_* 环境变量）
python evals/run_eval.py --mode real --max-retries 3 --concurrency 3
```

<details>
<summary><b>展开查看项目目录结构</b></summary>

```text
pr-review-workbench/
├── .github/workflows/ci.yml        # GitHub Actions CI（ruff + pytest + eslint + vitest + tsc + vite build）
├── API_CONTRACT.md                 # 前后端通信契约 v1.2（22 个接口组合 + 持久化 SSE + Tauri IPC）
├── docker-compose.yml              # 后端、Redis 与沙箱镜像构建编排
├── scripts/build_sidecar.ps1       # 一键构建 PyInstaller --onedir Sidecar 脚本
├── docs/screenshots/               # 主界面 / 源码 / 时间线 / 模型设置 / 沙箱设置截图
├── backend/
│   ├── pr-review-backend.spec      # PyInstaller --onedir 打包规范
│   ├── sidecar_main.py             # 桌面端 Sidecar 入口（自动日志轮转、演示模板与 --run-pytest）
│   ├── app/
│   │   ├── api/                    # REST、持久化 SSE、LLM/Sandbox/Workspace 设置与演示还原端点
│   │   ├── analysis/               # 词边界风险分级、Hunk 对齐分块与 Python AST 提取
│   │   ├── graph/                  # PRGraphState、5 节点、反思重试、MCP 工具调用与三重熔断
│   │   ├── llm/                    # OpenAI 兼容客户端（有界工具循环）、Windows DPAPI 加密与配置热切换
│   │   ├── sandbox/                # 多语言测试配置、Mock/Local/Docker 隔离与可选依赖镜像缓存
│   │   ├── mcp_tools/              # 多根目录只读 Git/文件 MCP Server
│   │   ├── services/               # 异步 RunManager（cancel/delete）、GitHub PR 集成、工作区与持久化 EventBus
│   │   └── db/                     # 持久连接 aiosqlite（WAL + 写锁）与 5 表仓储
│   ├── prompts/                    # planner / reviewer / fixer 系统提示词
│   ├── tests/                      # 单元、安全边界、异步持久化、Agent 反思与集成测试（56 项）
│   └── Dockerfile.sandbox*         # Debian Slim / Alpine / Ubuntu 24.04 离线沙箱镜像
├── frontend/
│   ├── eslint.config.js            # ESLint 9 扁平配置
│   ├── vitest.config.ts            # Vitest + jsdom 单元测试配置
│   ├── src/
│   │   ├── stores/slices/          # Zustand 模块化 Slice（uiSlice / liveSlice / mockSlice）
│   │   ├── components/             # Shiki 高亮、双栏 Diff、虚拟滚动 CodeViewer 与响应式抽屉
│   │   └── __tests__/              # Vitest + Testing Library 组件与状态回归测试
│   └── src-tauri/                  # Tauri v2 桌面壳（--onedir 资源、动态空闲端口 IPC 与原生目录选择器）
└── evals/
    ├── demo_repo/                  # 微型演示靶场（支持 /api/v1/demo/reset 一键还原）
    ├── dataset/                    # 18 条真实 Python 工程缺陷离线评测样本
    ├── run_eval.py                 # 单次修复 vs 多 Agent 自愈对比批跑脚本
    └── EVAL_REPORT.md              # deepseek-chat 实测离线评测报告
```

</details>

---

## 验证状态

| 检查项 | 命令 | 实测结果 |
| :--- | :--- | :--- |
| 后端全量单测与代码规范 | `ruff check` + `pytest -q` | **`0` 告警，`54 passed, 2 skipped`**（含 `aiosqlite`、`run_events` 重启重放、DPAPI、多根目录白名单、cancel/delete、反思+edits、MCP 工具调用、GitHub PR、多语言沙箱与依赖缓存） |
| 前端规范、单测与生产构建 | `eslint` + `vitest run` + `tsc -b` + `vite build` | **`0` 告警，`7 passed`，构建通过** |
| 18 条评测集基线校验 | `python evals/run_eval.py --mode dry-check` | **`18/18` 基线失败确认** |
| 18 条评测集真模型实测 | `python evals/run_eval.py --mode real`（`deepseek-chat`） | **通过率 `83.3%` → `94.4%`（`+11.1 pp`），`09`/`17` 经 2 轮反思挽回、`05` 1 轮通过** |
| `--onedir` Sidecar 独立冒烟 | `pr-review-backend.exe`（端口 `18765` + `--run-pytest`） | **通过**（`<1s` 就绪、动态端口 `/health` 返回 `0.3.0`、零新增 `%TEMP%\_MEI*`） |
| Docker 真容器 / Redis | `pytest tests/test_real_infra_and_apply.py` | 需本地启动 Docker Desktop / Redis 后执行（当前为上述 2 个 `skipped` 项） |
