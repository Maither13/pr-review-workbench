"""GitHub Pull Request URL parser, diff fetcher, and opt-in review comment poster."""
from __future__ import annotations

import re
from dataclasses import dataclass

import httpx

_GITHUB_PR_RE = re.compile(
    r"^https?://github\.com/([A-Za-z0-9_.-]+)/([A-Za-z0-9_.-]+)/pull/(\d+)(?:/.*)?$",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class GitHubPRRef:
    owner: str
    repo: str
    number: int
    canonical_url: str


@dataclass(frozen=True)
class GitHubPRData:
    ref: GitHubPRRef
    title: str
    base_ref: str
    head_ref: str
    raw_diff: str


def parse_github_pr_url(url: str) -> GitHubPRRef:
    cleaned = url.strip()
    match = _GITHUB_PR_RE.match(cleaned)
    if not match:
        raise ValueError(
            f"无效的 GitHub PR 链接：{url}（预期格式：https://github.com/<owner>/<repo>/pull/<number>）"
        )
    owner, repo, number_str = match.group(1), match.group(2), match.group(3)
    number = int(number_str)
    return GitHubPRRef(
        owner=owner,
        repo=repo,
        number=number,
        canonical_url=f"https://github.com/{owner}/{repo}/pull/{number}",
    )


def _github_headers(token: str, *, accept: str) -> dict[str, str]:
    headers = {
        "Accept": accept,
        "X-GitHub-Api-Version": "2022-11-28",
        "User-Agent": "pr-review-workbench/0.3.0",
    }
    if token.strip():
        headers["Authorization"] = f"Bearer {token.strip()}"
    return headers


async def fetch_github_pr_diff(
    pr_url: str,
    *,
    token: str = "",
    timeout_seconds: float = 20.0,
    transport: httpx.AsyncBaseTransport | None = None,
) -> GitHubPRData:
    ref = parse_github_pr_url(pr_url)
    api_url = f"https://api.github.com/repos/{ref.owner}/{ref.repo}/pulls/{ref.number}"

    async with httpx.AsyncClient(timeout=timeout_seconds, transport=transport) as client:
        meta_resp = await client.get(
            api_url,
            headers=_github_headers(token, accept="application/vnd.github+json"),
        )
        if meta_resp.status_code in {401, 403}:
            raise RuntimeError(
                f"GitHub API 鉴权或限流失败（HTTP {meta_resp.status_code}），请在设置中配置 GitHub Token。"
            )
        if meta_resp.status_code == 404:
            raise FileNotFoundError(f"未找到 GitHub PR：{ref.canonical_url}")
        meta_resp.raise_for_status()
        meta = meta_resp.json()

        diff_resp = await client.get(
            api_url,
            headers=_github_headers(token, accept="application/vnd.github.v3.diff"),
        )
        if diff_resp.status_code in {401, 403}:
            raise RuntimeError(f"拉取 PR Diff 鉴权失败（HTTP {diff_resp.status_code}）。")
        diff_resp.raise_for_status()

    return GitHubPRData(
        ref=ref,
        title=str(meta.get("title") or f"PR #{ref.number}"),
        base_ref=str((meta.get("base") or {}).get("ref") or ""),
        head_ref=str((meta.get("head") or {}).get("ref") or ""),
        raw_diff=diff_resp.text,
    )


async def post_github_pr_review(
    pr_url: str,
    *,
    token: str,
    body: str,
    event: str = "COMMENT",
    timeout_seconds: float = 20.0,
    transport: httpx.AsyncBaseTransport | None = None,
) -> str:
    """Post an opt-in review comment to a GitHub PR; never called without explicit user confirmation."""
    if not token.strip():
        raise ValueError("回写 GitHub PR 审查意见需要先在「设置」中配置 GitHub Token")
    ref = parse_github_pr_url(pr_url)
    api_url = f"https://api.github.com/repos/{ref.owner}/{ref.repo}/pulls/{ref.number}/reviews"

    async with httpx.AsyncClient(timeout=timeout_seconds, transport=transport) as client:
        resp = await client.post(
            api_url,
            headers=_github_headers(token, accept="application/vnd.github+json"),
            json={"body": body, "event": event},
        )
        if resp.status_code in {401, 403}:
            raise RuntimeError(f"发表 GitHub PR 评论鉴权失败（HTTP {resp.status_code}），请检查 Token 权限。")
        resp.raise_for_status()
        data = resp.json()
    return str(data.get("html_url") or ref.canonical_url)
