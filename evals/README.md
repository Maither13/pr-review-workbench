# Evals 与离线评测集

本目录包含演示靶场与 18 条真实工程缺陷离线评测集，用于量化对比**单次 LLM 直接修补（无沙箱反馈）**与**多 Agent 沙箱自愈闭环（AST + 静态审查 + 沙箱 pytest 回归 + 4,000 字符日志裁剪）**的效果差异。

## 目录说明

- `demo_repo/`：微型演示靶场，预埋 2 个典型缺陷（JWT 过期边界 `>` 漏判相等、Scope 校验误用 `any`）与 `pytest` 用例，供工作台默认开箱演示。
- `dataset/`：`18` 条独立 Python 缺陷样本（覆盖 `auth`、`security`、`parsing`、`reliability`、`finance`、`algorithms`、`api`、`config`、`data_structures` 9 大类别），每条含缺陷源码、真实 `pytest` 用例与 `meta.json`。
- `run_eval.py`：离线批跑评测脚本，自动输出 `EVAL_REPORT.md` 与 `results.json`。

## 运行方式

```powershell
# 1. 基线校验：确认全部 18 条样本在修复前均稳定失败（零 API 消耗）
python evals/run_eval.py --mode dry-check

# 2. 实跑真实模型对比评测（自动读取 backend/data/llm_settings.json 或 LLM_* 环境变量）
python evals/run_eval.py --mode real --max-retries 3 --concurrency 3
```
