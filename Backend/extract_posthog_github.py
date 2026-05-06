#!/usr/bin/env python3

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import asdict, dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

import requests

API_BASE = "https://api.github.com"
DEFAULT_PER_PAGE = 100
DEFAULT_TOP_N = 400
DEFAULT_WORKERS = 8

# Bot/tool accounts to exclude from analysis outputs.
BOT_PATTERNS = (
    r"\bbot\b",
    r"^dependabot(?:\[bot\])?$",
    r"^renovate(?:\[bot\])?$",
    r"^github-actions(?:\[bot\])?$",
    r"^actions-user$",
    r"^copilot(?:\[bot\])?$",
    r"^github-copilot(?:\[bot\])?$",
)

FEATURE_KEYWORDS = (
    "feature",
    "implement",
    "launch",
    "add ",
    "added",
    "introduce",
    "ship",
    "enable",
)
BUGFIX_KEYWORDS = (
    "fix",
    "bug",
    "hotfix",
    "patch",
    "regression",
    "correct",
    "error",
    "crash",
)
IMPORTANT_KEYWORDS = (
    "bug",
    "fix",
    "performance",
    "refactor",
    "migration",
    "feature",
    "infra",
    "rewrite",
    "stability",
    "reliability",
    "cleanup",
)


@dataclass
class LightweightPR:
    number: int
    url: str
    author: Optional[str]
    title: str
    body: str
    state: str
    merged: bool
    created_at: str
    updated_at: str
    closed_at: Optional[str]
    merged_at: Optional[str]
    labels: List[str]
    provisional_score: float = 0.0
    selected_for_deep_dive: bool = False


@dataclass
class DeepPR:
    number: int
    url: str
    author: Optional[str]
    title: str
    body: str
    state: str
    merged: bool
    created_at: str
    updated_at: str
    closed_at: Optional[str]
    merged_at: Optional[str]
    labels: List[str]
    provisional_score: float
    selected_for_deep_dive: bool
    files_changed: int
    additions: int
    deletions: int
    changed_files: List[Dict[str, Any]]
    commits: List[Dict[str, Any]]
    reviews: List[Dict[str, Any]]
    review_comments: List[Dict[str, Any]]
    issue_comments: List[Dict[str, Any]]
    requested_reviewers: List[str]
    linked_issues: List[int]
    review_count: int
    comment_count: int


class GitHubClient:
    def __init__(self, token: Optional[str], api_base: str = API_BASE) -> None:
        self.session = requests.Session()
        self.session.headers.update(
            {
                "Accept": "application/vnd.github+json",
                "X-GitHub-Api-Version": "2022-11-28",
                "User-Agent": "weave-impact-extractor",
            }
        )
        if token:
            self.session.headers["Authorization"] = f"Bearer {token}"
        self.api_base = api_base.rstrip("/")

    def request(self, method: str, path: str, *, params: Optional[dict] = None) -> Any:
        url = path if path.startswith("http") else f"{self.api_base}{path}"
        while True:
            resp = self.session.request(method, url, params=params, timeout=60)

            if resp.status_code == 403 and resp.headers.get("X-RateLimit-Remaining") == "0":
                reset = int(resp.headers.get("X-RateLimit-Reset", "0"))
                sleep_for = max(0, reset - int(time.time())) + 2
                print(f"[rate-limit] sleeping {sleep_for}s", file=sys.stderr)
                time.sleep(sleep_for)
                continue

            if resp.status_code >= 400:
                raise RuntimeError(
                    f"GitHub API error {resp.status_code} for {method} {url}: {resp.text[:500]}"
                )

            if resp.status_code == 204:
                return None

            return resp.json()

    def paginate(self, path: str, *, params: Optional[dict] = None) -> List[dict]:
        params = dict(params or {})
        params.setdefault("per_page", DEFAULT_PER_PAGE)
        page = 1
        out: List[dict] = []

        while True:
            page_params = dict(params)
            page_params["page"] = page
            data = self.request("GET", path, params=page_params)

            if not data:
                break
            if not isinstance(data, list):
                raise TypeError(f"Expected list from {path}, got {type(data)}")

            out.extend(data)
            if len(data) < params["per_page"]:
                break
            page += 1

        return out


def parse_iso(ts: Optional[str]) -> Optional[datetime]:
    if not ts:
        return None
    return datetime.fromisoformat(ts.replace("Z", "+00:00"))


def is_tool_account(login: Optional[str]) -> bool:
    if not login:
        return True
    s = login.lower().strip()
    return any(re.search(pattern, s) for pattern in BOT_PATTERNS)


def contains_any(text: str, keywords: Sequence[str]) -> bool:
    text = (text or "").lower()
    return any(k in text for k in keywords)


def percentile(sorted_values: Sequence[float], p: float) -> float:
    """Linear interpolation percentile for a pre-sorted list."""
    if not sorted_values:
        return 0.0
    if len(sorted_values) == 1:
        return float(sorted_values[0])
    if p <= 0:
        return float(sorted_values[0])
    if p >= 100:
        return float(sorted_values[-1])
    k = (len(sorted_values) - 1) * (p / 100.0)
    f = int(k)
    c = min(f + 1, len(sorted_values) - 1)
    if f == c:
        return float(sorted_values[f])
    d0 = sorted_values[f] * (c - k)
    d1 = sorted_values[c] * (k - f)
    return float(d0 + d1)


def active_weeks(prs: Sequence[dict]) -> int:
    weeks = set()
    for pr in prs:
        dt = parse_iso(pr.get("created_at"))
        if dt:
            weeks.add(dt.strftime("%G-W%V"))
    return len(weeks)


def folder_of_path(path: str) -> str:
    parts = (path or "").split("/")
    if len(parts) >= 2:
        return "/".join(parts[:2])
    if parts and parts[0]:
        return parts[0]
    return "<root>"


def extract_linked_issues(body: str) -> List[int]:
    nums = set()
    for match in re.finditer(r"(?:close[sd]?|fix(?:e[sd])?|resolve[sd]?)\s+#(\d+)", body or "", flags=re.I):
        nums.add(int(match.group(1)))
    return sorted(nums)


def get_requested_reviewers(detail: dict) -> List[str]:
    reviewers: List[str] = []
    for user in detail.get("requested_reviewers", []) or []:
        login = user.get("login")
        if login and not is_tool_account(login):
            reviewers.append(login)
    for team in detail.get("requested_teams", []) or []:
        slug = team.get("slug")
        if slug:
            reviewers.append(f"team:{slug}")
    return reviewers


def fetch_pr_lightweight(client: GitHubClient, repo: str, since: datetime) -> List[LightweightPR]:
    """Fetch PRs using only the list endpoint.

    This is the fast pass. It does not call PR detail, reviews, commits,
    files, or comments endpoints.
    """
    out: List[LightweightPR] = []
    page = 1

    while True:
        prs = client.request(
            "GET",
            f"/repos/{repo}/pulls",
            params={
                "state": "all",
                "sort": "created",
                "direction": "desc",
                "per_page": DEFAULT_PER_PAGE,
                "page": page,
            },
        )

        if not prs:
            break
        if not isinstance(prs, list):
            raise TypeError(f"Expected list from /repos/{repo}/pulls, got {type(prs)}")

        stop = False
        for pr in prs:
            created_at = parse_iso(pr.get("created_at"))
            if not created_at:
                continue
            if created_at < since:
                stop = True
                break

            author = (pr.get("user") or {}).get("login")
            if is_tool_account(author):
                continue

            labels = [label.get("name", "") for label in pr.get("labels", []) if label.get("name")]
            out.append(
                LightweightPR(
                    number=pr["number"],
                    url=pr["html_url"],
                    author=author,
                    title=pr.get("title", ""),
                    body=pr.get("body") or "",
                    state=pr.get("state", ""),
                    merged=bool(pr.get("merged_at")),
                    created_at=pr.get("created_at", ""),
                    updated_at=pr.get("updated_at", ""),
                    closed_at=pr.get("closed_at"),
                    merged_at=pr.get("merged_at"),
                    labels=labels,
                )
            )

        if stop or len(prs) < DEFAULT_PER_PAGE:
            break
        page += 1

    return out


def compute_percentiles(prs: Sequence[LightweightPR]) -> Dict[str, float]:
    review_proxy = sorted(
        (
            1 if (p.merged or contains_any(f"{p.title}\n{p.body}\n{' '.join(p.labels)}", IMPORTANT_KEYWORDS)) else 0
            for p in prs
        ),
    )
    comment_proxy = sorted(
        (
            1 if contains_any(f"{p.title}\n{p.body}\n{' '.join(p.labels)}", IMPORTANT_KEYWORDS) else 0
            for p in prs
        ),
    )
    file_proxy = sorted(
        (
            2 if contains_any(f"{p.title}\n{p.body}\n{' '.join(p.labels)}", IMPORTANT_KEYWORDS) else 0
            for p in prs
        ),
    )
    recency_proxy = sorted(
        (
            (datetime.now(timezone.utc) - parse_iso(p.created_at)).days if parse_iso(p.created_at) else 0
            for p in prs
        ),
    )

    return {
        "review_proxy_p50": percentile(review_proxy, 50),
        "review_proxy_p75": percentile(review_proxy, 75),
        "comment_proxy_p50": percentile(comment_proxy, 50),
        "comment_proxy_p75": percentile(comment_proxy, 75),
        "file_proxy_p50": percentile(file_proxy, 50),
        "file_proxy_p75": percentile(file_proxy, 75),
        "recency_proxy_p50": percentile(recency_proxy, 50),
        "recency_proxy_p75": percentile(recency_proxy, 75),
    }


def provisional_score(pr: LightweightPR, pctl: Dict[str, float]) -> float:
    """Score PRs for deep-dive selection.

    This is lightweight and relative to repository behavior.
    """
    score = 0.0
    text = f"{pr.title}\n{pr.body}\n{' '.join(pr.labels)}"

    if pr.merged:
        score += 4.0

    if contains_any(text, IMPORTANT_KEYWORDS):
        score += 3.0

    if contains_any(text, FEATURE_KEYWORDS):
        score += 1.0
    if contains_any(text, BUGFIX_KEYWORDS):
        score += 1.0

    if pr.merged and score >= 4.0:
        score += 1.0

    created_at = parse_iso(pr.created_at)
    if created_at is not None:
        age_days = (datetime.now(timezone.utc) - created_at).days
        if age_days <= 30:
            score += 1.0
        if age_days <= 7:
            score += 0.5

    if contains_any(text, ("core", "infra", "auth", "billing", "ingest", "pipeline", "performance")):
        score += 1.0

    return score


def select_top_prs(prs: List[LightweightPR], top_n: int) -> List[LightweightPR]:
    if not prs:
        return []

    pctl = compute_percentiles(prs)
    for pr in prs:
        pr.provisional_score = provisional_score(pr, pctl)

    prs_sorted = sorted(
        prs,
        key=lambda p: (
            p.provisional_score,
            1 if p.merged else 0,
            p.created_at,
            p.number,
        ),
        reverse=True,
    )
    selected = prs_sorted[:top_n]
    selected_ids = {p.number for p in selected}
    for pr in prs:
        pr.selected_for_deep_dive = pr.number in selected_ids
    return selected


def get_review_count(pr_number: int, repo: str, client: GitHubClient) -> List[dict]:
    return client.paginate(f"/repos/{repo}/pulls/{pr_number}/reviews")


def normalize_deep_pr(pr: LightweightPR, client: GitHubClient, repo: str) -> DeepPR:
    detail = client.request("GET", f"/repos/{repo}/pulls/{pr.number}")
    files = client.paginate(f"/repos/{repo}/pulls/{pr.number}/files")
    commits = client.paginate(f"/repos/{repo}/pulls/{pr.number}/commits")
    reviews = [r for r in client.paginate(f"/repos/{repo}/pulls/{pr.number}/reviews") if not is_tool_account((r.get("user") or {}).get("login"))]
    review_comments = [c for c in client.paginate(f"/repos/{repo}/pulls/{pr.number}/comments") if not is_tool_account((c.get("user") or {}).get("login"))]
    issue_comments = [c for c in client.paginate(f"/repos/{repo}/issues/{pr.number}/comments") if not is_tool_account((c.get("user") or {}).get("login"))]

    changed_files = [
        {
            "filename": f.get("filename"),
            "status": f.get("status"),
            "additions": f.get("additions", 0),
            "deletions": f.get("deletions", 0),
            "changes": f.get("changes", 0),
            "patch": f.get("patch"),
        }
        for f in files
    ]

    return DeepPR(
        number=pr.number,
        url=detail["html_url"],
        author=(detail.get("user") or {}).get("login"),
        title=detail.get("title", ""),
        body=detail.get("body") or "",
        state=detail.get("state", ""),
        merged=bool(detail.get("merged_at")),
        created_at=detail.get("created_at", ""),
        updated_at=detail.get("updated_at", ""),
        closed_at=detail.get("closed_at"),
        merged_at=detail.get("merged_at"),
        labels=[label.get("name", "") for label in detail.get("labels", []) if label.get("name")],
        provisional_score=pr.provisional_score,
        selected_for_deep_dive=True,
        files_changed=detail.get("changed_files", len(files)),
        additions=detail.get("additions", 0),
        deletions=detail.get("deletions", 0),
        changed_files=changed_files,
        commits=[
            {
                "sha": c.get("sha"),
                "author": ((c.get("author") or {}).get("login") if c.get("author") else None),
                "committer": ((c.get("committer") or {}).get("login") if c.get("committer") else None),
                "message": ((c.get("commit") or {}).get("message")),
                "timestamp": ((c.get("commit") or {}).get("author") or {}).get("date"),
            }
            for c in commits
        ],
        reviews=[
            {
                "id": r.get("id"),
                "user": (r.get("user") or {}).get("login"),
                "state": r.get("state"),
                "body": r.get("body") or "",
                "submitted_at": r.get("submitted_at"),
            }
            for r in reviews
        ],
        review_comments=[
            {
                "id": c.get("id"),
                "user": (c.get("user") or {}).get("login"),
                "path": c.get("path"),
                "body": c.get("body") or "",
                "created_at": c.get("created_at"),
            }
            for c in review_comments
        ],
        issue_comments=[
            {
                "id": c.get("id"),
                "user": (c.get("user") or {}).get("login"),
                "body": c.get("body") or "",
                "created_at": c.get("created_at"),
            }
            for c in issue_comments
        ],
        requested_reviewers=get_requested_reviewers(detail),
        linked_issues=extract_linked_issues(detail.get("body") or ""),
        review_count=len(reviews),
        comment_count=len(review_comments) + len(issue_comments),
    )


def dump_json(path: Path, payload: Any) -> None:
    path.write_text(json.dumps(payload, indent=2, sort_keys=True), encoding="utf-8")


def main() -> None:
    parser = argparse.ArgumentParser(description="Extract PostHog GitHub data into JSON.")
    parser.add_argument("--repo", default="PostHog/posthog", help="GitHub repo, e.g. PostHog/posthog")
    parser.add_argument("--days", type=int, default=90, help="Lookback window in days")
    parser.add_argument("--top-n", type=int, default=DEFAULT_TOP_N, help="How many PRs to deep-dive")
    parser.add_argument("--raw-out", default="raw_prs.json", help="Output path for raw PR JSON")
    parser.add_argument("--deep-out", default="deep_prs.json", help="Output path for deep PR JSON")
    parser.add_argument("--workers", type=int, default=DEFAULT_WORKERS, help="Parallel workers for deep dive")
    args = parser.parse_args()

    token = os.getenv("GITHUB_TOKEN")
    if not token:
        print("WARNING: GITHUB_TOKEN is not set. You may hit GitHub rate limits.", file=sys.stderr)

    client = GitHubClient(token)
    since = datetime.now(timezone.utc) - timedelta(days=args.days)

    print(f"Fetching PRs for {args.repo} since {since.isoformat()}", file=sys.stderr)
    lightweight_prs = fetch_pr_lightweight(client, args.repo, since)
    print(f"Found {len(lightweight_prs)} PRs in the window", file=sys.stderr)

    selected = select_top_prs(lightweight_prs, min(args.top_n, len(lightweight_prs)))
    print(f"Selected {len(selected)} PRs for deep dive", file=sys.stderr)

    deep_prs: List[DeepPR] = []
    if selected:
        with ThreadPoolExecutor(max_workers=max(1, args.workers)) as executor:
            future_map = {
                executor.submit(normalize_deep_pr, pr, client, args.repo): pr for pr in selected
            }
            done = 0
            total = len(future_map)
            for future in as_completed(future_map):
                pr = future_map[future]
                done += 1
                print(f"[deep {done}/{total}] PR #{pr.number}", file=sys.stderr)
                deep_prs.append(future.result())

    raw_prs_sorted = sorted(
        lightweight_prs,
        key=lambda p: (
            p.provisional_score,
            1 if p.selected_for_deep_dive else 0,
            p.merged,
            p.created_at,
            p.number,
        ),
        reverse=True,
    )
    deep_prs_sorted = sorted(
        deep_prs,
        key=lambda p: (
            p.provisional_score,
            p.review_count,
            p.comment_count,
            p.files_changed,
            p.created_at,
            p.number,
        ),
        reverse=True,
    )

    raw_path = Path(args.raw_out)
    deep_path = Path(args.deep_out)

    dump_json(raw_path, [asdict(p) for p in raw_prs_sorted])
    dump_json(deep_path, [asdict(p) for p in deep_prs_sorted])

    summary = {
        "repo": args.repo,
        "days": args.days,
        "since": since.isoformat(),
        "raw_pr_count": len(raw_prs_sorted),
        "deep_pr_count": len(deep_prs_sorted),
        "raw_out": str(raw_path),
        "deep_out": str(deep_path),
    }
    print(json.dumps(summary, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
