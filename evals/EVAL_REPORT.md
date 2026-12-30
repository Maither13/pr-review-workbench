# PR Review Workbench 离线评测报告（Eval Harness）

- **评测时间**：`2026-12-30 09:24 UTC`
- **评测模型**：`deepseek-chat`（`https://api.deepseek.com/v1`）
- **样本规模**：`18` 条真实工程缺陷样本（涵盖鉴权、安全、解析、财务精度、算法、缓存、限流、熔断等维度）
- **最大修复轮数**：`3`（启用防篡改测试校验 + 重复报错哈希熔断 + 4,000 字符头尾日志裁剪）

## 核心量化指标对比

| 评测维度 | 单次 LLM 直接修复（无沙箱反馈） | 多 Agent 沙箱自愈闭环（Workbench） | 变化 / 收益 |
| :--- | :---: | :---: | :---: |
| **单测通过率** | `15/18` (**83.3%**) | `17/18` (**94.4%**) | **+11.1 pp** |
| **平均修复轮数（全样本 / 通过样本）** | `1.00` | `1.22` / `1.12` | 失败时自动回流修正 |
| **单样本平均 Token 消耗** | `2700` | `3815` | 可控预算内收敛 |
| **日志裁剪压缩（累计字符）** | — | `67,786` → `61,955` | **减少 8.6%** |

## 分样本明细

| 样本 ID | 类别 | 难度 | 单次直接修复 | 多 Agent 自愈 | 修复轮数 | Token（单次 / 自愈） | 备注 |
| :--- | :--- | :---: | :---: | :---: | :---: | :---: | :--- |
| `01_jwt_expiry_and_scope` | `auth` | `easy` | **PASS** | **PASS** | `1` | `2413` / `2796` | 一次通过 |
| `02_lru_cache_eviction` | `data_structures` | `medium` | **FAIL** | **FAIL** | `3` | `2594` / `8075` | pytest exit=1 |
| `03_rate_limiter_sliding_window` | `reliability` | `medium` | **PASS** | **PASS** | `1` | `2591` / `3572` | 一次通过 |
| `04_semver_comparator` | `parsing` | `medium` | **PASS** | **PASS** | `1` | `3422` / `3959` | 一次通过 |
| `05_csv_quoted_parser` | `parsing` | `medium` | **PASS** | **PASS** | `1` | `2750` / `3976` | 一次通过 |
| `06_rbac_wildcard_matcher` | `security` | `medium` | **PASS** | **PASS** | `1` | `2506` / `2542` | 一次通过 |
| `07_retry_backoff_jitter` | `reliability` | `easy` | **PASS** | **PASS** | `1` | `2169` / `2661` | 一次通过 |
| `08_currency_decimal_rounding` | `finance` | `medium` | **PASS** | **PASS** | `1` | `2601` / `3108` | 一次通过 |
| `09_path_jail_sanitizer` | `security` | `medium` | **FAIL** | **PASS** | `2` | `2035` / `4426` | 自愈挽回 |
| `10_webhook_hmac_verifier` | `security` | `medium` | **PASS** | **PASS** | `1` | `3217` / `3600` | 一次通过 |
| `11_interval_merger` | `algorithms` | `easy` | **PASS** | **PASS** | `1` | `2206` / `2904` | 一次通过 |
| `12_pagination_cursor` | `api` | `easy` | **PASS** | **PASS** | `1` | `2700` / `3071` | 一次通过 |
| `13_deep_config_merge` | `config` | `medium` | **PASS** | **PASS** | `1` | `2329` / `2863` | 一次通过 |
| `14_dag_cycle_detector` | `algorithms` | `hard` | **PASS** | **PASS** | `1` | `2489` / `3110` | 一次通过 |
| `15_cron_range_expander` | `parsing` | `hard` | **PASS** | **PASS** | `1` | `3554` / `4160` | 一次通过 |
| `16_log_redactor` | `security` | `medium` | **PASS** | **PASS** | `1` | `2721` / `3290` | 一次通过 |
| `17_circuit_breaker_fsm` | `reliability` | `medium` | **FAIL** | **PASS** | `2` | `3694` / `7470` | 自愈挽回 |
| `18_sql_like_escape_and_in` | `security` | `medium` | **PASS** | **PASS** | `1` | `2616` / `3082` | 一次通过 |
