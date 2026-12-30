"""Offline evaluation harness comparing single-shot LLM fixing vs. PR Review Workbench sandbox self-healing.

Usage:
  # 1. Verify all dataset cases cleanly fail baseline pytest (zero API cost):
  python evals/run_eval.py --mode dry-check

  # 2. Run real LLM benchmark (reads backend/data/llm_settings.json or LLM_* env vars):
  python evals/run_eval.py --mode real --max-retries 3 --concurrency 3
"""
from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys
import tempfile
import time
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
BACKEND_DIR = PROJECT_ROOT / "backend"
DATASET_DIR = PROJECT_ROOT / "evals" / "dataset"

_PYLIBS_DIR = BACKEND_DIR / ".pylibs"
_EXTRA_PATHS = [
    str(_p)
    for _p in (BACKEND_DIR, _PYLIBS_DIR, _PYLIBS_DIR / "win32", _PYLIBS_DIR / "win32" / "lib", _PYLIBS_DIR / "Pythonwin")
    if _p.is_dir()
]
for _p in reversed(_EXTRA_PATHS):
    if _p not in sys.path:
        sys.path.insert(0, _p)
_existing_pp = os.environ.get("PYTHONPATH", "")
os.environ["PYTHONPATH"] = os.pathsep.join(_EXTRA_PATHS + ([_existing_pp] if _existing_pp else []))

from app.analysis.ast_analyzer import analyze_repo_files  # noqa: E402
from app.analysis.diff_parser import parse_unified_diff  # noqa: E402
from app.config import Settings  # noqa: E402
from app.graph.edges import compute_error_hash  # noqa: E402
from app.llm.client import OpenAICompatibleLLMClient  # noqa: E402
from app.llm.settings_service import LLMSettingsService  # noqa: E402
from app.mcp_tools.git_server import SafeRepoToolBox  # noqa: E402
from app.sandbox.docker_runner import LocalTempSandboxRunner  # noqa: E402
from app.sandbox.patch_utils import (  # noqa: E402
    PatchApplyError,
    PatchValidationError,
    build_unified_diff_from_edits,
    validate_unified_patch,
)


@dataclass
class CaseEvalResult:
    case_id: str
    category: str
    difficulty: str
    title: str
    baseline_exit_code: int
    single_shot_passed: bool
    single_shot_tokens: int
    single_shot_error: str | None
    multi_agent_passed: bool
    multi_agent_retries: int
    multi_agent_tokens: int
    multi_agent_reason: str | None
    raw_log_chars: int
    trimmed_log_chars: int
    duration_ms: int


def load_cases(limit: int | None = None) -> list[tuple[Path, dict]]:
    cases: list[tuple[Path, dict]] = []
    for meta_path in sorted(DATASET_DIR.glob("*/meta.json")):
        meta = json.loads(meta_path.read_text(encoding="utf-8"))
        cases.append((meta_path.parent, meta))
    return cases[:limit] if limit else cases


def _numbered_source(case_dir: Path, filename: str) -> dict[str, str]:
    content = (case_dir / filename).read_text(encoding="utf-8")
    numbered = "\n".join(f"{idx:>4}| {line}" for idx, line in enumerate(content.splitlines(), start=1))
    return {filename: numbered}


async def run_dry_check(cases: list[tuple[Path, dict]]) -> int:
    with tempfile.TemporaryDirectory(prefix="prwb_eval_dry_") as tmp:
        runner = LocalTempSandboxRunner(archive_dir=Path(tmp) / "logs", max_concurrency=4, timeout_seconds=15)
        passed_baseline = 0
        for case_dir, meta in cases:
            res = await runner.run_pytest(repo_path=case_dir, proposed_patch="", retry_count=0)
            status = "FAIL(expected)" if res.exit_code != 0 else "UNEXPECTED_PASS"
            if res.exit_code == 0:
                passed_baseline += 1
            print(
                f"  [{status}] {meta['id']:32s} exit={res.exit_code} "
                f"raw_chars={len(res.raw_logs):5d} trimmed_chars={len(res.trimmed_logs):4d}"
            )
        print(f"\nDry-check complete: {len(cases)} cases checked, {len(cases) - passed_baseline}/{len(cases)} fail baseline as expected.")
        return 0 if passed_baseline == 0 else 1


async def eval_single_case(
    case_dir: Path,
    meta: dict,
    llm: OpenAICompatibleLLMClient,
    runner: LocalTempSandboxRunner,
    *,
    max_retries: int,
) -> CaseEvalResult:
    started = time.perf_counter()
    toolbox = SafeRepoToolBox(DATASET_DIR)
    rel_dir = case_dir.name
    raw_diff = toolbox.get_pr_diff(repo_rel_path=rel_dir, pr_id=meta["id"])
    parsed = parse_unified_diff(raw_diff)
    file_line_map = {item.path: item.changed_lines for item in parsed.files}
    ast_contexts = [s.to_prompt_context() for s in analyze_repo_files(case_dir, file_line_map).values()]
    sources = _numbered_source(case_dir, meta["module"])

    # Baseline pytest run (captures raw & trimmed logs).
    baseline = await runner.run_pytest(repo_path=case_dir, proposed_patch="", retry_count=0)
    raw_log_chars = len(baseline.raw_logs)
    trimmed_log_chars = len(baseline.trimmed_logs)

    # ---- Strategy A: Single-shot direct fix (code-only, NO pytest execution feedback) ----
    single_passed = False
    single_tokens = 0
    single_error: str | None = None
    try:
        review = await llm.review_code(
            pr_id=meta["id"],
            changed_files=parsed.to_changed_files(),
            diff_chunks=parsed.chunks or [raw_diff],
            ast_contexts=ast_contexts,
        )
        single_tokens += review.tokens_used
        proposal = await llm.generate_patch(
            pr_id=meta["id"],
            review_issues=review.issues,
            trimmed_logs="(No sandbox test output available in single-shot baseline.)",
            retry_count=0,
            ast_contexts=ast_contexts,
            source_contexts=sources,
        )
        single_tokens += proposal.tokens_used
        try:
            compiled_patch = (
                build_unified_diff_from_edits(case_dir, proposal.edits, forbid_test_modification=True)
                if proposal.edits
                else proposal.patch_diff
            )
            validate_unified_patch(compiled_patch, forbid_test_modification=True)
            verify = await runner.run_pytest(repo_path=case_dir, proposed_patch=compiled_patch, retry_count=1)
            single_passed = verify.exit_code == 0
            if not single_passed:
                single_error = f"pytest exit={verify.exit_code}"
        except (PatchValidationError, PatchApplyError) as exc:
            single_error = f"validation: {exc}"
    except Exception as exc:
        single_error = str(exc)

    # ---- Strategy B: Multi-Agent Workbench loop (AST + Review + Sandbox feedback + Reflection + Search/Replace edits) ----
    ma_passed = False
    ma_retries = 0
    ma_tokens = 0
    ma_reason: str | None = None
    try:
        review_b = await llm.review_code(
            pr_id=meta["id"],
            changed_files=parsed.to_changed_files(),
            diff_chunks=parsed.chunks or [raw_diff],
            ast_contexts=ast_contexts,
        )
        ma_tokens += review_b.tokens_used

        current_logs = baseline.trimmed_logs
        error_hashes: list[str] = [compute_error_hash(current_logs)]
        prev_error: str | None = None
        repair_history: list[dict[str, object]] = []

        for attempt in range(max_retries):
            ma_retries = attempt + 1
            proposal_b = await llm.generate_patch(
                pr_id=meta["id"],
                review_issues=review_b.issues,
                trimmed_logs=current_logs,
                retry_count=attempt,
                ast_contexts=ast_contexts,
                previous_error=prev_error,
                source_contexts=sources,
                repair_history=repair_history[-2:] or None,
            )
            ma_tokens += proposal_b.tokens_used

            try:
                compiled_b = (
                    build_unified_diff_from_edits(case_dir, proposal_b.edits, forbid_test_modification=True)
                    if proposal_b.edits
                    else proposal_b.patch_diff
                )
                validate_unified_patch(compiled_b, forbid_test_modification=True)
            except (PatchValidationError, PatchApplyError) as exc:
                prev_error = f"Patch rejected/failed to compile: {exc}"
                ma_reason = prev_error
                repair_history.append(
                    {
                        "attempt": ma_retries,
                        "summary": proposal_b.summary,
                        "patch": (proposal_b.patch_diff or json.dumps(proposal_b.edits, ensure_ascii=False))[:1600],
                        "error": prev_error,
                    }
                )
                continue

            run_res = await runner.run_pytest(
                repo_path=case_dir,
                proposed_patch=compiled_b,
                retry_count=ma_retries,
            )
            raw_log_chars += len(run_res.raw_logs)
            trimmed_log_chars += len(run_res.trimmed_logs)

            if run_res.exit_code == 0:
                ma_passed = True
                ma_reason = None
                break

            current_logs = run_res.trimmed_logs
            prev_error = f"Previous patch failed in sandbox (exit={run_res.exit_code}). Re-check failing assertion carefully."
            repair_history.append(
                {
                    "attempt": ma_retries,
                    "summary": proposal_b.summary,
                    "patch": compiled_b[:2000],
                    "error": current_logs[:1500],
                }
            )
            h = compute_error_hash(current_logs)
            error_hashes.append(h)
            if len(error_hashes) >= 2 and error_hashes[-1] == error_hashes[-2]:
                ma_reason = f"circuit_breaker: stagnant failure hash {h[:8]}"
                break
            ma_reason = f"pytest exit={run_res.exit_code}"
    except Exception as exc:
        ma_reason = str(exc)

    duration_ms = int((time.perf_counter() - started) * 1000)
    return CaseEvalResult(
        case_id=meta["id"],
        category=meta["category"],
        difficulty=meta["difficulty"],
        title=meta["title"],
        baseline_exit_code=baseline.exit_code,
        single_shot_passed=single_passed,
        single_shot_tokens=single_tokens,
        single_shot_error=single_error,
        multi_agent_passed=ma_passed,
        multi_agent_retries=ma_retries,
        multi_agent_tokens=ma_tokens,
        multi_agent_reason=ma_reason,
        raw_log_chars=raw_log_chars,
        trimmed_log_chars=trimmed_log_chars,
        duration_ms=duration_ms,
    )


def render_report(results: list[CaseEvalResult], *, model: str, base_url: str, max_retries: int) -> str:
    total = len(results)
    ss_pass = sum(1 for r in results if r.single_shot_passed)
    ma_pass = sum(1 for r in results if r.multi_agent_passed)
    ss_rate = (ss_pass / total * 100.0) if total else 0.0
    ma_rate = (ma_pass / total * 100.0) if total else 0.0
    avg_retries_all = sum(r.multi_agent_retries for r in results) / total if total else 0.0
    passed_runs = [r for r in results if r.multi_agent_passed]
    avg_retries_pass = sum(r.multi_agent_retries for r in passed_runs) / len(passed_runs) if passed_runs else 0.0
    avg_ss_tokens = sum(r.single_shot_tokens for r in results) / total if total else 0.0
    avg_ma_tokens = sum(r.multi_agent_tokens for r in results) / total if total else 0.0
    total_raw_chars = sum(r.raw_log_chars for r in results)
    total_trimmed_chars = sum(r.trimmed_log_chars for r in results)
    trim_saved_pct = (
        (1.0 - total_trimmed_chars / total_raw_chars) * 100.0 if total_raw_chars > 0 else 0.0
    )
    now = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")

    lines = [
        "# PR Review Workbench 离线评测报告（Eval Harness）",
        "",
        f"- **评测时间**：`{now}`",
        f"- **评测模型**：`{model}`（`{base_url}`）",
        f"- **样本规模**：`{total}` 条真实工程缺陷样本（涵盖鉴权、安全、解析、财务精度、算法、缓存、限流、熔断等维度）",
        f"- **最大修复轮数**：`{max_retries}`（启用防篡改测试校验 + 重复报错哈希熔断 + 4,000 字符头尾日志裁剪）",
        "",
        "## 核心量化指标对比",
        "",
        "| 评测维度 | 单次 LLM 直接修复（无沙箱反馈） | 多 Agent 沙箱自愈闭环（Workbench） | 变化 / 收益 |",
        "| :--- | :---: | :---: | :---: |",
        f"| **单测通过率** | `{ss_pass}/{total}` (**{ss_rate:.1f}%**) | `{ma_pass}/{total}` (**{ma_rate:.1f}%**) | **+{ma_rate - ss_rate:.1f} pp** |",
        f"| **平均修复轮数（全样本 / 通过样本）** | `1.00` | `{avg_retries_all:.2f}` / `{avg_retries_pass:.2f}` | 失败时自动回流修正 |",
        f"| **单样本平均 Token 消耗** | `{avg_ss_tokens:.0f}` | `{avg_ma_tokens:.0f}` | 可控预算内收敛 |",
        f"| **日志裁剪压缩（累计字符）** | — | `{total_raw_chars:,}` → `{total_trimmed_chars:,}` | **减少 {trim_saved_pct:.1f}%** |",
        "",
        "## 分样本明细",
        "",
        "| 样本 ID | 类别 | 难度 | 单次直接修复 | 多 Agent 自愈 | 修复轮数 | Token（单次 / 自愈） | 备注 |",
        "| :--- | :--- | :---: | :---: | :---: | :---: | :---: | :--- |",
    ]
    for r in results:
        ss_icon = "PASS" if r.single_shot_passed else "FAIL"
        ma_icon = "PASS" if r.multi_agent_passed else "FAIL"
        note = r.multi_agent_reason or (
            "自愈挽回" if (r.multi_agent_passed and not r.single_shot_passed) else "一次通过"
        )
        lines.append(
            f"| `{r.case_id}` | `{r.category}` | `{r.difficulty}` | **{ss_icon}** | **{ma_icon}** "
            f"| `{r.multi_agent_retries}` | `{r.single_shot_tokens}` / `{r.multi_agent_tokens}` | {note} |"
        )
    lines.append("")
    return "\n".join(lines)


async def run_real_eval(cases: list[tuple[Path, dict]], *, max_retries: int, concurrency: int) -> int:
    settings = Settings()
    llm_svc = LLMSettingsService(settings)
    cfg = llm_svc.config
    if cfg.provider != "openai_compatible":
        raise SystemExit("Configured LLM provider is not 'openai_compatible'. Configure backend/data/llm_settings.json or LLM_* env vars.")

    llm = OpenAICompatibleLLMClient(
        base_url=cfg.base_url,
        api_key=cfg.api_key,
        model=cfg.model,
        timeout_seconds=90.0,
        max_parse_retries=2,
    )

    # Pre-flight connectivity check so offline/sandboxed runs fail fast instead of producing 18 empty errors.
    from app.api.schemas import LLMTestRequest

    probe = await llm_svc.test_connection(LLMTestRequest(base_url=cfg.base_url, model=cfg.model))
    if not probe.ok:
        raise SystemExit(f"Pre-flight LLM connectivity check failed: {probe.message}")
    print(f"[eval] Pre-flight OK: {cfg.model} ({probe.message})", flush=True)

    sem = asyncio.Semaphore(concurrency)
    results: list[CaseEvalResult] = []

    with tempfile.TemporaryDirectory(prefix="prwb_eval_real_") as tmp:
        runner = LocalTempSandboxRunner(
            archive_dir=Path(tmp) / "logs",
            max_concurrency=max(2, concurrency),
            timeout_seconds=20,
            forbid_test_modification=True,
        )

        async def _worker(idx: int, case_dir: Path, meta: dict) -> CaseEvalResult:
            async with sem:
                res = await eval_single_case(case_dir, meta, llm, runner, max_retries=max_retries)
                print(
                    f"[{idx:02d}/{len(cases):02d}] {res.case_id:32s} "
                    f"single={'PASS' if res.single_shot_passed else 'FAIL'} "
                    f"multi={'PASS' if res.multi_agent_passed else 'FAIL'} "
                    f"retries={res.multi_agent_retries} tokens={res.multi_agent_tokens} ({res.duration_ms}ms)",
                    flush=True,
                )
                return res

        results = await asyncio.gather(
            *(_worker(idx, cdir, meta) for idx, (cdir, meta) in enumerate(cases, start=1))
        )

    results.sort(key=lambda r: r.case_id)
    report_md = render_report(results, model=cfg.model, base_url=cfg.base_url, max_retries=max_retries)
    report_path = PROJECT_ROOT / "evals" / "EVAL_REPORT.md"
    json_path = PROJECT_ROOT / "evals" / "results.json"
    report_path.write_text(report_md, encoding="utf-8")
    json_path.write_text(
        json.dumps([asdict(r) for r in results], ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    print(f"\nSaved report to {report_path} and raw results to {json_path}")
    return 0


def main() -> None:
    parser = argparse.ArgumentParser(description="PR Review Workbench offline evaluation harness.")
    parser.add_argument("--mode", choices=["dry-check", "real"], default="dry-check")
    parser.add_argument("--max-retries", type=int, default=3)
    parser.add_argument("--concurrency", type=int, default=3)
    parser.add_argument("--limit", type=int, default=None)
    parser.add_argument("--log-file", type=Path, default=None)
    args = parser.parse_args()

    log_fh = None
    if args.log_file is not None:
        args.log_file.parent.mkdir(parents=True, exist_ok=True)
        log_fh = open(args.log_file, "w", encoding="utf-8", buffering=1)
        sys.stdout = log_fh
        sys.stderr = log_fh

    try:
        cases = load_cases(limit=args.limit)
        if not cases:
            raise SystemExit(f"No evaluation cases found under {DATASET_DIR}")

        if args.mode == "dry-check":
            raise SystemExit(asyncio.run(run_dry_check(cases)))
        raise SystemExit(asyncio.run(run_real_eval(cases, max_retries=args.max_retries, concurrency=args.concurrency)))
    finally:
        if log_fh is not None:
            log_fh.close()


if __name__ == "__main__":
    main()
