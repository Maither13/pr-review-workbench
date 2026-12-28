<div align="center">

# PR Review Workbench

**多 Agent 自动化 PR 审查、零信任沙箱自愈与人工审批桌面工作台**

LangGraph 状态机 · FastAPI + SSE · Docker 零信任沙箱 · MCP 安全工具层 · React 19 & Tauri v2 一体化桌面端

<p>
  <img alt="Python >=3.11" src="https://img.shields.io/badge/Python-%3E%3D3.11%20(3.13%20verified)-18181b?style=flat-square&logo=python&logoColor=e4e4e7" />
  <img alt="FastAPI" src="https://img.shields.io/badge/FastAPI-SSE%20%2B%20Pydantic%20v2-18181b?style=flat-square&logo=fastapi&logoColor=34d399" />
  <img alt="LangGraph" src="https://img.shields.io/badge/LangGraph-SQLite%20Checkpointer-18181b?style=flat-square" />
  <img alt="React 19" src="https://img.shields.io/badge/React%2019-Tailwind%20v4-18181b?style=flat-square&logo=react&logoColor=e4e4e7" />
  <img alt="Tauri v2" src="https://img.shields.io/badge/Tauri%20v2-Sidecar%20Desktop-18181b?style=flat-square&logo=tauri&logoColor=fbbf24" />
  <img alt="Pytest" src="https://img.shields.io/badge/Pytest-42%20passed-065f46?style=flat-square" />
  <img alt="Eval Pass Rate" src="https://img.shields.io/badge/Eval%20(18%20bugs)-88.9%25%20(%2B5.6pp)-1d4ed8?style=flat-square" />
  <a href="https://github.com/Maither13/pr-review-workbench/actions/workflows/ci.yml"><img alt="CI" src="https://github.com/Maither13/pr-review-workbench/actions/workflows/ci.yml/badge.svg" /></a>
</p>

[界面预览](#界面预览) · [架构设计](#架构设计) · [离线评测基准](#离线评测基准) · [工程与安全治理](#工程与安全治理) · [快速开始](#快速开始) · [验证状态](#验证状态)

<br />

<img src="docs/screenshots/workbench-approval.png" alt="PR Review Workbench 主界面、行内代码高亮与自动滑出的审批抽屉" width="100%" />

</div>

---

## 为什么做这个项目

单纯把 Git Diff 丢给大模型做 Code Review 往往停留在“纸面建议”——误报多、无法验证补丁能不能过单测、也没有人工审批与安全边界。**PR Review Workbench** 把代码审查做成了可验证、可恢复、可量化的工程闭环：

- **可恢复编排**：基于 LangGraph 5 节点状态机 + `AsyncSqliteSaver`，支持断电续传、`interrupt()` 人工审批挂起/打回重修，以及从任意历史快照创建 `@replay` 分支。
- **零信任执行闭环**：在临时副本或无公网只读 Docker 容器中真跑 `pytest`，将裁剪后的报错堆栈回灌给 Fixer 自愈；配合最大重试、Token 预算与重复报错哈希三重熔断防止死循环。
- **开箱即用桌面端**：内置 PyInstaller FastAPI Sidecar 的 Tauri v2 桌面工作台，支持浏览器演示模式、本地联调、Docker 沙箱与本地/云端 OpenAI 兼容模型（含无 Key 的 Ollama/vLLM）免重启热切换。

---

## 界面预览

<table>
  <tr>
    <td width="50%" valign="top">
      <img src="docs/screenshots/workbench-source.png" alt="收起抽屉后的全宽源码视图与风险标注" width="100%" />
      <p align="center"><sub><b>全宽源码视图</b> · 抽屉收起释放代码视野，按风险等级行内着色标注，顶部保留待审批提醒条</sub></p>
    </td>
    <td width="50%" valign="top">
      <img src="docs/screenshots/workbench-timeline.png" alt="右侧抽屉中的实时 SSE 过程时间线" width="100%" />
      <p align="center"><sub><b>实时过程时间线</b> · 抽屉内串联 SSE 节点状态跃迁、沙箱单测耗时与自愈修复轮次</sub></p>
    </td>
  </tr>
  <tr>
    <td width="50%" valign="top">
      <img src="docs/screenshots/workbench-settings.png" alt="模型与 API 密钥热切换设置弹窗" width="100%" />
      <p align="center"><sub><b>模型与密钥热切换</b> · 原生 <code>&lt;dialog&gt;</code> 弹窗，预设 DeepSeek / OpenAI / 通义千问 / Ollama（无 Key 回环可用），跨域名测试禁止复用已存密钥</sub></p>
    </td>
    <td width="50%" valign="top">
      <img src="docs/screenshots/workbench-sandbox.png" alt="沙箱模式与 Docker Linux 发行版预设切换" width="100%" />
      <p align="center"><sub><b>沙箱环境热切换</b> · 一键切换模拟 / 本地副本 / Docker 容器，内置 Debian Slim / Alpine / Ubuntu 24.04 预设与镜像检测</sub></p>
    </td>
  </tr>
</table>

---

## 架构设计

```mermaid
flowchart LR
  subgraph Workflow["LangGraph 5 节点状态机（AsyncSqliteSaver Checkpointer）"]
    direction LR
    P["diff_planner<br/>Diff 解析 + Python AST"] --> R["code_reviewer<br/>并发切片审查 + 去重"]
    R --> S["sandbox_runner<br/>隔离跑 pytest + 日志裁剪"]
    S -- "失败且未触发熔断" --> F["self_healing_fixer<br/>精确行号上下文生成补丁"]
    F -- "校验白名单后重测" --> S
    S -- "通过 / 触发三重熔断" --> H["hitl_gate<br/>interrupt() 挂起审批"]
    H -- "revise 打回重修" --> F
  end

  MCP["只读 MCP / SafeRepoToolBox<br/>路径白名单 + 禁用 --no-index"] -.-> P
  MCP -.-> R
  GUARD["补丁防篡改防线<br/>拦截测试文件 / 重命名 / pytest 配置"] -.-> F
  GUARD -.-> S
  H -- "SSE 实时推流 / REST" --> UI["React 19 + Tailwind v4<br/>Tauri v2 + Sidecar 桌面端"]
  UI -- "approve / revise / reject" --> H
```

---

## 离线评测基准

我们在 [`evals/dataset/`](evals/dataset/) 构建了 **18 条真实工程 Python 缺陷样本**（覆盖鉴权边界、LRU 缓存、滑动窗口限流、SemVer、RFC 4180 CSV、RBAC 拒绝优先、指数退避、十进制计费精度、路径穿越前缀碰撞、Webhook HMAC 防重放、区间合并、分页、深拷贝合并、DAG 环检测、Cron 展开、日志脱敏、熔断器状态机、SQL LIKE 转义），并通过 [`evals/run_eval.py`](evals/run_eval.py) 在真实 **`deepseek-chat`** 上执行对比实测（完整明细见 [`evals/EVAL_REPORT.md`](evals/EVAL_REPORT.md)）：

| 评测维度 | 单次 LLM 直接修复（无沙箱反馈） | 多 Agent 沙箱自愈闭环（Workbench） | 实测收益 |
| :--- | :---: | :---: | :---: |
| **单测通过率（18 样本）** | `15 / 18` (**83.3%**) | `16 / 18` (**88.9%**) | **+5.6 pp** |
| **平均修复轮数（全样本 / 通过样本）** | `1.00` | `1.22` / `1.00` | 失败自动回流 |
| **单样本平均 Token 消耗** | `2,428` | `3,333` | 预算内收敛 |
| **日志裁剪压缩（累计字符）** | — | `66,125` → `60,304`（超限样本单次 `9,893` → `4,072`） | **总计减少 8.8%（超限样本 -58.8%）** |

- **自愈挽回实证**：`09_path_jail_sanitizer` 与 `17_circuit_breaker_fsm` 在无沙箱直接修复下均失败，注入真实 `pytest` 失败堆栈后一次自愈通过。
- **熔断机制实证**：`05_csv_quoted_parser` 在连续报错停滞时准确触发 `stagnant failure hash` 熔断保护并交由人工接管，同时触发 4,000 字符头尾裁剪。

---

## 工程与安全治理

| 模块 | 核心实现 |
| :--- | :--- |
| **持久化状态机与时间旅行** | `AsyncSqliteSaver` 落盘快照；支持进程崩溃恢复、打回重修（预算触顶自动顺延余量、单轮消费后清空补充指令）及 `@replay` 分支重跑（自动重置落盘与重试状态） |
| **零信任隔离沙箱** | 支持 `mock` / `local` / `docker` 三模式热切换；Docker 强制断网、`read_only`、`cap_drop=ALL`、`no-new-privileges`、`128m` tmpfs 及过滤拷贝（跳过 `.git`/`.venv`/`node_modules`） |
| **纵深安全边界** | 1）MCP 只读 Git 工具禁止 `--no-index`、`-C`、绝对路径与父目录穿越；2）补丁防篡改校验全量检查 `diff --git`/`---`/`+++`/`rename` 及 `pyproject.toml`/`pytest.ini`/`conftest.py`/`*.pth`；3）LLM 连通性测试仅同源复用已存密钥并阻断云元数据/链路本地 SSRF；4）创建任务前置校验 `repo_path`，绝不静默回退到工作区根目录 |
| **有界流式推流与归档** | SSE 断线历史重放 + `EventBus` 内存双界限淘汰（防长跑内存膨胀）；超 `4,000` 字符日志保留前 `1,000` + 后 `3,000` 字符并落盘全量归档查询 |
| **Tauri v2 Sidecar 桌面端** | Rust 启动时通过 `/health` 精确识别自有后端，无黑窗拉起内置 PyInstaller Sidecar、退出清理完整进程树；Sidecar 自动写 `sidecar.log`（超 2 MB 轮转）并平缓预热消除冷启动离线闪烁 |
| **界面打磨** | 分层暗色抽屉布局、原生 `<dialog>` 弹窗（含新建/日志/设置）、行内反引号自动渲染代码胶囊、DiffViewer 自动换行开关与高对比度辅助信息 |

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
> 完整接口规范见 [`API_CONTRACT.md`](API_CONTRACT.md) 与 `http://127.0.0.1:8000/docs`。

### 3. 接入真实大模型 / 本地 Ollama / Docker 沙箱

- **界面热切换（推荐）**：点击顶栏右上角齿轮 →「模型与密钥」选预设（DeepSeek / OpenAI / 通义千问 / Ollama 本地）并测试保存；本地回环 Ollama/vLLM 支持**无 API Key 直接运行**。
- **Docker 沙箱镜像**：
  ```powershell
  docker build -f backend/Dockerfile.sandbox -t pr-workbench-sandbox:latest backend
  # 可选发行版：backend/Dockerfile.sandbox.alpine | backend/Dockerfile.sandbox.ubuntu
  ```
- **Docker Compose 启动**：`docker compose --profile full up --build`（见 [`docker-compose.yml`](docker-compose.yml)）。
- **独立只读 MCP 服务**：`python -m app.mcp_tools.git_server --root ..`

### 4. 一键构建 Tauri v2 + Sidecar 桌面安装包（Windows）

```powershell
# 1. 使用 PyInstaller 规范构建内置 FastAPI Sidecar（自动输出到 frontend/src-tauri/binaries/）
powershell -ExecutionPolicy Bypass -File .\scripts\build_sidecar.ps1

# 2. 构建 Tauri v2 NSIS 安装包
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
├── .github/workflows/ci.yml        # GitHub Actions CI（ruff + pytest + tsc + vite build）
├── API_CONTRACT.md                 # 前后端通信契约 v1.1（16 个接口组合 + SSE + 设置）
├── docker-compose.yml              # 后端、Redis 与沙箱镜像构建编排
├── scripts/build_sidecar.ps1       # 一键构建 PyInstaller Sidecar 脚本
├── docs/screenshots/               # 主界面 / 源码 / 时间线 / 模型设置 / 沙箱设置截图
├── backend/
│   ├── pr-review-backend.spec      # PyInstaller 打包规范
│   ├── sidecar_main.py             # 桌面端 Sidecar 入口（自动日志轮转与 --run-pytest）
│   ├── app/
│   │   ├── api/                    # REST、SSE 流与 LLM / Sandbox 运行时设置端点
│   │   ├── analysis/               # Git Diff 解析与 Python AST 依赖提取
│   │   ├── graph/                  # PRGraphState、5 节点、三重熔断路由与 Checkpointer 编排
│   │   ├── llm/                    # OpenAI 兼容客户端（支持无 Key 回环）与同源安全配置服务
│   │   ├── sandbox/                # Mock / LocalTemp / Docker 隔离执行器、防篡改校验与日志裁剪
│   │   ├── mcp_tools/              # 只读 Git/文件 MCP Server（禁 --no-index 与路径穿越）
│   │   ├── services/               # RunManager、Redis/内存缓存与有界 EventBus
│   │   └── db/                     # SQLite WAL 连接与 4 表仓储
│   ├── prompts/                    # planner / reviewer / fixer 系统提示词
│   ├── tests/                      # 单元、安全边界、工作流集成与回归测试（44 项）
│   └── Dockerfile.sandbox*         # Debian Slim / Alpine / Ubuntu 24.04 离线沙箱镜像
├── frontend/
│   ├── src/                        # React 19 + Tailwind v4 + Zustand 抽屉式工作台
│   └── src-tauri/                  # Tauri v2 桌面壳（/health 探测、Sidecar 启停与最小 CSP）
└── evals/
    ├── demo_repo/                  # 微型演示靶场（JWT 边界 + Scope 缺陷）
    ├── dataset/                    # 18 条真实 Python 工程缺陷离线评测样本
    ├── run_eval.py                 # 单次修复 vs 多 Agent 自愈对比批跑脚本
    └── EVAL_REPORT.md              # deepseek-chat 实测离线评测报告
```

</details>

---

## 验证状态

| 检查项 | 命令 | 实测结果 |
| :--- | :--- | :--- |
| 后端全量单测与安全回归 | `pytest -q` | **`42 passed, 2 skipped`**（含 `--no-index`、补丁重命名/配置防篡改、跨域名 Key 外泄、无 Key 回环、`revise`/`replay`、只读检视端点等） |
| 前端类型检查与生产构建 | `npx tsc -b && npx vite build` | **通过**（`0` 错误） |
| 18 条评测集基线校验 | `python evals/run_eval.py --mode dry-check` | **`18/18` 基线失败确认** |
| 18 条评测集真模型实测 | `python evals/run_eval.py --mode real`（`deepseek-chat`） | **通过率 `83.3%` → `88.9%`（`+5.6 pp`），停滞熔断与日志裁剪均实测触发** |
| Sidecar 独立运行冒烟 | `pr-review-backend-x86_64-pc-windows-msvc.exe` | **通过**（`~1s` 就绪，真跑 `local` `pytest` 1 轮自愈） |
| Docker 真容器 / Redis | `pytest tests/test_real_infra_and_apply.py` | 需本地启动 Docker Desktop / Redis 后执行（当前为上述 2 个 `skipped` 项） |
