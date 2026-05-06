#!/usr/bin/env python3
"""Aggregate and score engineers from raw_prs.json and deep_prs.json.

This script is designed for the PostHog engineering-impact take-home.

Inputs:
  - raw_prs.json   : lightweight metadata for all PRs in the 90-day window
  - deep_prs.json  : deep-enriched data for the top PRs selected earlier

Outputs:
  - engineers.json       : ranked engineer-level rows with subscores and evidence
  - top5_engineers.json   : concise summary for the dashboard
  - scoring_notes.txt     : human-readable scoring explanation

Scoring model (locked before looking at results):
  - Leverage      30%
  - Delivery      25%
  - Quality       20%
  - Ownership     15%
  - Consistency   10%

Tie handling:
  - Keep full precision for internal ranking.
  - Use deterministic tie-breakers.
  - Flag near-equal scores as tied for display when within a small epsilon.

Design choices:
  - Normalize before weighting.
  - Winsorize at the 95th percentile to reduce outlier compression.
  - Exclude obvious bots/noisy accounts.
  - Use raw_prs for coverage and consistency, deep_prs for richer signals.
  - IMPORTANT: PR counts are deduplicated by PR number so raw and deep do not double count.

Usage:
  python build_engineer_scores.py
  python build_engineer_scores.py --raw raw_prs.json --deep deep_prs.json
"""
from __future__ import annotations

import argparse
import json
import math
import statistics
from collections import Counter, defaultdict
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple


DEFAULT_RAW = "raw_prs.json"
DEFAULT_DEEP = "deep_prs.json"
DEFAULT_ENGINEERS_OUT = "engineers.json"
DEFAULT_TOP5_OUT = "top5_engineers.json"
DEFAULT_NOTES_OUT = "scoring_notes.txt"

# Locked weights.
WEIGHTS = {
    "leverage": 0.30,
    "delivery": 0.25,
    "quality": 0.20,
    "ownership": 0.15,
    "consistency": 0.10,
}

# Display tie threshold on a 0-100 final score scale.
TIE_EPSILON = 0.25

BOT_PATTERNS = (
    "[bot]",
    "bot",
    "dependabot",
    "github-actions",
    "actions-user",
    "renovate",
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
QUALITY_KEYWORDS = (
    "fix",
    "bug",
    "stability",
    "reliability",
    "performance",
    "refactor",
    "cleanup",
    "migration",
)


def load_json(path: Path) -> Any:
    with path.open("r", encoding="utf-8") as f:
        return json.load(f)


def parse_iso(ts: Optional[str]) -> Optional[datetime]:
    if not ts:
        return None
    try:
        return datetime.fromisoformat(ts.replace("Z", "+00:00"))
    except Exception:
        return None


def is_bot(login: Optional[str]) -> bool:
    if not login:
        return True
    lower = login.lower()
    return any(p in lower for p in BOT_PATTERNS)


def contains_any(text: str, keywords: Tuple[str, ...]) -> bool:
    t = (text or "").lower()
    return any(k in t for k in keywords)


def percentile(sorted_values: List[float], p: float) -> float:
    if not sorted_values:
        return 0.0
    if len(sorted_values) == 1:
        return float(sorted_values[0])
    if p <= 0:
        return float(sorted_values[0])
    if p >= 100:
        return float(sorted_values[-1])
    k = (len(sorted_values) - 1) * (p / 100.0)
    f = int(math.floor(k))
    c = int(math.ceil(k))
    if f == c:
        return float(sorted_values[f])
    return float(sorted_values[f] * (c - k) + sorted_values[c] * (k - f))


def winsorized_bounds(values: List[float], upper_p: float = 95.0) -> Tuple[float, float]:
    if not values:
        return 0.0, 0.0
    clean = sorted(float(v) for v in values)
    cap = percentile(clean, upper_p)
    clipped = [min(float(v), cap) for v in clean]
    return float(min(clipped)), float(max(clipped))


def clamp01(x: float) -> float:
    return max(0.0, min(1.0, x))


def minmax_scale(value: float, min_v: float, max_v: float) -> float:
    if max_v <= min_v:
        return 0.0
    return clamp01((value - min_v) / (max_v - min_v))


def safe_median(vals: List[float]) -> float:
    return float(statistics.median(vals)) if vals else 0.0


def active_weeks_for_prs(prs: List[dict]) -> int:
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


def classify_pr(title: str, body: str, labels: List[str]) -> Tuple[bool, bool, bool]:
    text = f"{title}\n{body}\n{' '.join(labels)}"
    is_feature = contains_any(text, FEATURE_KEYWORDS)
    is_bugfix = contains_any(text, BUGFIX_KEYWORDS)
    is_quality = contains_any(text, QUALITY_KEYWORDS)
    return is_feature, is_bugfix, is_quality


def estimate_files_changed(pr: dict) -> int:
    if pr.get("files_changed") is not None:
        try:
            return int(pr.get("files_changed") or 0)
        except Exception:
            return 0
    changed_files = pr.get("changed_files")
    if isinstance(changed_files, list):
        return len(changed_files)
    return 0


def count_list(x: Any) -> int:
    return len(x) if isinstance(x, list) else 0


def normalize_value(value: float, bounds: Tuple[float, float]) -> float:
    return minmax_scale(float(value), bounds[0], bounds[1])


def unique_pr_index(raw: List[dict], deep: List[dict]) -> Dict[int, Dict[str, Any]]:
    """Build a unique PR index keyed by PR number.

    Raw is the base universe; deep overwrites any overlapping PR with richer fields.
    This prevents double counting when aggregating merged PRs or other PR-level metrics.
    """
    index: Dict[int, Dict[str, Any]] = {}

    for pr in raw:
        num = pr.get("number")
        if isinstance(num, int):
            index[num] = dict(pr)
            index[num]["_source"] = "raw"

    for pr in deep:
        num = pr.get("number")
        if not isinstance(num, int):
            continue
        # Overlay deep fields onto the raw record so we keep a single canonical PR row.
        merged = dict(index.get(num, {}))
        merged.update(pr)
        merged["_source"] = "deep"
        index[num] = merged

    return index


def build_engineer_buckets(raw: List[dict], deep: List[dict]) -> Dict[str, Dict[str, Any]]:
    """Create per-engineer buckets from raw and deep datasets.

    Raw gives full coverage and consistency. Deep gives richer review/comment/files signals.
    PR-level counts are deduplicated elsewhere by PR number.
    """
    buckets: Dict[str, Dict[str, Any]] = defaultdict(lambda: {
        "login": None,
        "raw_prs": [],
        "deep_prs": [],
        "review_authored": [],
        "review_comments_authored": [],
        "issue_comments_authored": [],
        "paths_seen": Counter(),
        "labels_seen": Counter(),
        "evidence": [],
    })

    def bucket(login: str) -> Dict[str, Any]:
        b = buckets[login]
        b["login"] = login
        return b

    # Raw pass: full coverage and consistency.
    for pr in raw:
        login = pr.get("author")
        if is_bot(login):
            continue
        if not login:
            continue
        b = bucket(login)
        b["raw_prs"].append(pr)
        for label in pr.get("labels") or []:
            b["labels_seen"][str(label).lower()] += 1
        if len(b["evidence"]) < 6:
            b["evidence"].append({
                "type": "pr",
                "number": pr.get("number"),
                "title": pr.get("title"),
                "url": pr.get("url"),
                "source": "raw",
            })

    # Deep pass: richer signals and review/comment authorship.
    for pr in deep:
        login = pr.get("author")
        if is_bot(login):
            continue
        if not login:
            continue
        b = bucket(login)
        b["deep_prs"].append(pr)
        for label in pr.get("labels") or []:
            b["labels_seen"][str(label).lower()] += 1

        for f in pr.get("changed_files") or []:
            filename = f.get("filename")
            if filename:
                b["paths_seen"][folder_of_path(filename)] += 1

        if len(b["evidence"]) < 12:
            b["evidence"].append({
                "type": "pr",
                "number": pr.get("number"),
                "title": pr.get("title"),
                "url": pr.get("url"),
                "review_count": pr.get("review_count", 0),
                "comment_count": pr.get("comment_count", 0),
                "files_changed": pr.get("files_changed", 0),
                "source": "deep",
            })

        # Reviews authored by engineers are leverage.
        for review in pr.get("reviews") or []:
            reviewer = review.get("user")
            if is_bot(reviewer) or not reviewer:
                continue
            rb = bucket(reviewer)
            rb["review_authored"].append({
                "pr_number": pr.get("number"),
                "pr_title": pr.get("title"),
                "pr_url": pr.get("url"),
                "state": review.get("state"),
                "submitted_at": review.get("submitted_at"),
            })
            if len(rb["evidence"]) < 12:
                rb["evidence"].append({
                    "type": "review",
                    "pr_number": pr.get("number"),
                    "pr_title": pr.get("title"),
                    "pr_url": pr.get("url"),
                    "state": review.get("state"),
                    "source": "deep",
                })

        # Review comments authored by engineers are also leverage.
        for rc in pr.get("review_comments") or []:
            commenter = rc.get("user")
            if is_bot(commenter) or not commenter:
                continue
            cb = bucket(commenter)
            cb["review_comments_authored"].append({
                "pr_number": pr.get("number"),
                "pr_title": pr.get("title"),
                "pr_url": pr.get("url"),
                "path": rc.get("path"),
                "created_at": rc.get("created_at"),
            })

        # Issue comments authored by engineers are also leverage.
        for ic in pr.get("issue_comments") or []:
            commenter = ic.get("user")
            if is_bot(commenter) or not commenter:
                continue
            cb = bucket(commenter)
            cb["issue_comments_authored"].append({
                "pr_number": pr.get("number"),
                "pr_title": pr.get("title"),
                "pr_url": pr.get("url"),
                "created_at": ic.get("created_at"),
            })

    return buckets


def build_feature_spaces(buckets: Dict[str, Dict[str, Any]], raw_index: Dict[int, Dict[str, Any]]) -> Dict[str, Any]:
    """Create feature vectors and normalization bounds.

    Important: PR-level counts use unique PRs from the raw universe, not raw+deep concatenation.
    """
    feature_rows: Dict[str, Dict[str, float]] = {}

    for login, b in buckets.items():
        raw_prs = b["raw_prs"]
        deep_prs = b["deep_prs"]

        # Unique PR numbers for this engineer from the raw universe.
        raw_numbers = {int(p["number"]) for p in raw_prs if isinstance(p.get("number"), int)}
        deep_numbers = {int(p["number"]) for p in deep_prs if isinstance(p.get("number"), int)}

        # Canonical PRs for this engineer are taken from raw_index to guarantee deduplication.
        canonical_raw_prs = [raw_index[n] for n in raw_numbers if n in raw_index]
        canonical_deep_prs = [raw_index[n] for n in deep_numbers if n in raw_index]

        raw_merged_prs = [p for p in canonical_raw_prs if p.get("merged") is True]
        deep_merged_prs = [p for p in canonical_deep_prs if p.get("merged") is True]

        # Delivery features: shipped work and meaningful change types.
        feature_pr_count = 0
        bugfix_pr_count = 0
        quality_tagged_pr_count = 0
        for pr in raw_merged_prs:
            labels = [str(x) for x in (pr.get("labels") or [])]
            is_feature, is_bugfix, is_quality = classify_pr(
                str(pr.get("title") or ""),
                str(pr.get("body") or ""),
                labels,
            )
            feature_pr_count += 1 if is_feature else 0
            bugfix_pr_count += 1 if is_bugfix else 0
            quality_tagged_pr_count += 1 if is_quality else 0

        # Use deep merged PRs for size discipline signal.
        deep_merged_files = [float(estimate_files_changed(p)) for p in deep_merged_prs]
        median_files_changed = safe_median(deep_merged_files)

        # Leverage features.
        reviews_given_count = len(b["review_authored"])
        review_comments_count = len(b["review_comments_authored"])
        issue_comments_count = len(b["issue_comments_authored"])
        unique_prs_reviewed = len({r["pr_number"] for r in b["review_authored"]})

        # Ownership / consistency features.
        raw_pr_count = len(raw_numbers)
        deep_pr_count = len(deep_numbers)
        active_weeks_count = active_weeks_for_prs(canonical_raw_prs)
        breadth_count = len([k for k, v in b["paths_seen"].items() if v > 0])
        merged_rate = (len(raw_merged_prs) / raw_pr_count) if raw_pr_count else 0.0
        prs_per_week = (raw_pr_count / 13.0) if raw_pr_count else 0.0

        feature_rows[login] = {
            # delivery
            "merged_pr_count": float(len(raw_merged_prs)),
            "feature_pr_count": float(feature_pr_count),
            "bugfix_pr_count": float(bugfix_pr_count),
            "quality_tagged_pr_count": float(quality_tagged_pr_count),
            "median_files_changed": float(median_files_changed),
            # leverage
            "reviews_given_count": float(reviews_given_count),
            "review_comments_count": float(review_comments_count),
            "issue_comments_count": float(issue_comments_count),
            "unique_prs_reviewed": float(unique_prs_reviewed),
            # ownership
            "raw_pr_count": float(raw_pr_count),
            "deep_pr_count": float(deep_pr_count),
            "active_weeks_count": float(active_weeks_count),
            "breadth_count": float(breadth_count),
            # consistency
            "merged_rate": float(merged_rate),
            "prs_per_week": float(prs_per_week),
        }

    # Gather bounds per metric family.
    families: Dict[str, List[float]] = defaultdict(list)
    for _, row in feature_rows.items():
        for k, v in row.items():
            families[k].append(float(v))

    bounds: Dict[str, Tuple[float, float]] = {}
    for metric, values in families.items():
        bounds[metric] = winsorized_bounds(values, 95.0)

    return {
        "feature_rows": feature_rows,
        "bounds": bounds,
    }


def score_engineers(buckets: Dict[str, Dict[str, Any]], feature_space: Dict[str, Any]) -> List[Dict[str, Any]]:
    feature_rows: Dict[str, Dict[str, float]] = feature_space["feature_rows"]
    bounds: Dict[str, Tuple[float, float]] = feature_space["bounds"]

    rows: List[Dict[str, Any]] = []

    for login, feats in feature_rows.items():
        b = buckets[login]

        # Normalized component values.
        # Delivery: shipped work + meaningful shipped work + discipline.
        delivery_components = {
            "merged_pr_count": normalize_value(feats["merged_pr_count"], bounds["merged_pr_count"]),
            "feature_pr_count": normalize_value(feats["feature_pr_count"], bounds["feature_pr_count"]),
            "bugfix_pr_count": normalize_value(feats["bugfix_pr_count"], bounds["bugfix_pr_count"]),
            # Smaller median files changed indicates less churn / better discipline.
            "pr_size_discipline": 1.0 - normalize_value(feats["median_files_changed"], bounds["median_files_changed"]) if feats["median_files_changed"] > 0 else 0.0,
        }
        delivery_score = (
            0.45 * delivery_components["merged_pr_count"]
            + 0.20 * delivery_components["feature_pr_count"]
            + 0.20 * delivery_components["bugfix_pr_count"]
            + 0.15 * delivery_components["pr_size_discipline"]
        )

        # Leverage: reviews/comments authored, unique PRs reviewed.
        leverage_components = {
            "reviews_given_count": normalize_value(feats["reviews_given_count"], bounds["reviews_given_count"]),
            "review_comments_count": normalize_value(feats["review_comments_count"], bounds["review_comments_count"]),
            "issue_comments_count": normalize_value(feats["issue_comments_count"], bounds["issue_comments_count"]),
            "unique_prs_reviewed": normalize_value(feats["unique_prs_reviewed"], bounds["unique_prs_reviewed"]),
        }
        leverage_score = (
            0.40 * leverage_components["reviews_given_count"]
            + 0.30 * leverage_components["review_comments_count"]
            + 0.15 * leverage_components["issue_comments_count"]
            + 0.15 * leverage_components["unique_prs_reviewed"]
        )

        # Quality: bugfix work + quality-tagged work + less churn.
        quality_components = {
            "bugfix_pr_count": normalize_value(feats["bugfix_pr_count"], bounds["bugfix_pr_count"]),
            "quality_tagged_pr_count": normalize_value(feats["quality_tagged_pr_count"], bounds["quality_tagged_pr_count"]),
            "pr_size_discipline": 1.0 - normalize_value(feats["median_files_changed"], bounds["median_files_changed"]) if feats["median_files_changed"] > 0 else 0.0,
        }
        quality_score = (
            0.45 * quality_components["bugfix_pr_count"]
            + 0.35 * quality_components["quality_tagged_pr_count"]
            + 0.20 * quality_components["pr_size_discipline"]
        )

        # Ownership: sustained activity and cross-system breadth.
        ownership_components = {
            "active_weeks_count": normalize_value(feats["active_weeks_count"], bounds["active_weeks_count"]),
            "breadth_count": normalize_value(feats["breadth_count"], bounds["breadth_count"]),
            "raw_pr_count": normalize_value(feats["raw_pr_count"], bounds["raw_pr_count"]),
            "deep_pr_count": normalize_value(feats["deep_pr_count"], bounds["deep_pr_count"]),
        }
        ownership_score = (
            0.35 * ownership_components["active_weeks_count"]
            + 0.30 * ownership_components["breadth_count"]
            + 0.20 * ownership_components["raw_pr_count"]
            + 0.15 * ownership_components["deep_pr_count"]
        )

        # Consistency: steady throughput and healthy merge rate.
        consistency_components = {
            "prs_per_week": clamp01(feats["prs_per_week"] / 5.0),
            "active_weeks_count": normalize_value(feats["active_weeks_count"], bounds["active_weeks_count"]),
            "merged_rate": normalize_value(feats["merged_rate"], bounds["merged_rate"]),
        }
        consistency_score = (
            0.40 * consistency_components["prs_per_week"]
            + 0.35 * consistency_components["active_weeks_count"]
            + 0.25 * consistency_components["merged_rate"]
        )

        # Final score kept at full precision internally.
        final_score = (
            WEIGHTS["leverage"] * leverage_score
            + WEIGHTS["delivery"] * delivery_score
            + WEIGHTS["quality"] * quality_score
            + WEIGHTS["ownership"] * ownership_score
            + WEIGHTS["consistency"] * consistency_score
        ) * 100.0

        rows.append({
            "login": login,
            "final_score": float(final_score),
            "final_score_display": round(float(final_score), 2),
            "subscores": {
                "leverage": float(leverage_score * 100.0),
                "delivery": float(delivery_score * 100.0),
                "quality": float(quality_score * 100.0),
                "ownership": float(ownership_score * 100.0),
                "consistency": float(consistency_score * 100.0),
            },
            "weights": WEIGHTS,
            "components": {
                "delivery": delivery_components,
                "leverage": leverage_components,
                "quality": quality_components,
                "ownership": ownership_components,
                "consistency": consistency_components,
            },
            "raw_metrics": {
                **feats,
                "review_authored_count": len(b["review_authored"]),
                "review_comments_authored_count": len(b["review_comments_authored"]),
                "issue_comments_authored_count": len(b["issue_comments_authored"]),
            },
            "evidence": b["evidence"][:10],
        })

    # Deterministic tie-breakers: final score, then meaningful sub-scores, then stable login.
    rows.sort(
        key=lambda r: (
            r["final_score"],
            r["subscores"]["leverage"],
            r["subscores"]["delivery"],
            r["subscores"]["quality"],
            r["subscores"]["ownership"],
            r["subscores"]["consistency"],
            r["raw_metrics"]["merged_pr_count"],
            r["raw_metrics"]["reviews_given_count"],
            r["login"],
        ),
        reverse=True,
    )

    # Add stable rank + display rank/tie labels.
    prev_score = None
    display_rank = 0
    group_start_rank = 0
    for idx, row in enumerate(rows, 1):
        row["rank"] = idx
        if prev_score is None or abs(row["final_score"] - prev_score) > TIE_EPSILON:
            display_rank = idx
            group_start_rank = idx
            row["is_tied_with_previous"] = False
            row["display_rank"] = display_rank
            row["display_rank_label"] = f"#{display_rank}"
        else:
            row["is_tied_with_previous"] = True
            row["display_rank"] = group_start_rank
            row["display_rank_label"] = f"Tied #{group_start_rank}"
        prev_score = row["final_score"]

    return rows


def build_top5_summary(engineers: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    top5 = engineers[:5]
    out: List[Dict[str, Any]] = []
    for row in top5:
        out.append({
            "rank": row["rank"],
            "display_rank": row["display_rank"],
            "display_rank_label": row["display_rank_label"],
            "login": row["login"],
            "final_score": row["final_score"],
            "final_score_display": row["final_score_display"],
            "is_tied_with_previous": row["is_tied_with_previous"],
            "subscores": row["subscores"],
            "weights": row["weights"],
            "explanation": (
                f"{row['display_rank_label']} because leverage ({row['subscores']['leverage']:.1f}) "
                f"and delivery ({row['subscores']['delivery']:.1f}) were strongest, with supporting quality, "
                f"ownership, and consistency signals."
            ),
            "evidence": row.get("evidence", [])[:5],
        })
    return out


def write_scoring_notes(path: Path) -> None:
    text = """FINAL SCORING MODEL
===================

Locked weights:
- Leverage: 30%
- Delivery: 25%
- Quality: 20%
- Ownership: 15%
- Consistency: 10%

Why this model:
- Leverage is weighted highest because reviews, review comments, and issue comments amplify other engineers' output.
- Delivery matters because merged PRs represent shipped work.
- Quality captures bug-fixing and disciplined changes.
- Ownership captures breadth across the codebase and sustained responsibility.
- Consistency rewards steady contribution across the 90-day window.

Normalization:
- Every metric is normalized before weighting.
- Raw values are winsorized at the 95th percentile, then min-max scaled.
- This reduces outlier compression and makes dimensions comparable.

Noise handling:
- Obvious bot accounts are excluded from ranking.
- Merge commits are not used as a ranking signal.
- Unmerged PRs contribute to coverage/consistency, but not as the main shipped-impact signal.

Tie handling:
- Internal ranking keeps full precision.
- Deterministic tie-breakers are used in this order:
  1) final score
  2) leverage
  3) delivery
  4) quality
  5) ownership
  6) consistency
  7) merged PR count
  8) reviews given count
  9) login (stable fallback)
- For display, scores within a small epsilon are marked as tied.

Interpretation:
- final_score is a 0-100 score.
- subscores show the component contributions.
- evidence contains examples that justify each rank.
"""
    path.write_text(text, encoding="utf-8")


def main() -> None:
    parser = argparse.ArgumentParser(description="Aggregate and score engineers from GitHub JSON files.")
    parser.add_argument("--raw", default=DEFAULT_RAW, help="Path to raw_prs.json")
    parser.add_argument("--deep", default=DEFAULT_DEEP, help="Path to deep_prs.json")
    parser.add_argument("--engineers-out", default=DEFAULT_ENGINEERS_OUT, help="Output JSON path for engineer rankings")
    parser.add_argument("--top5-out", default=DEFAULT_TOP5_OUT, help="Output JSON path for top 5 summary")
    parser.add_argument("--notes-out", default=DEFAULT_NOTES_OUT, help="Output text file for scoring notes")
    args = parser.parse_args()

    raw_path = Path(args.raw)
    deep_path = Path(args.deep)
    engineers_out = Path(args.engineers_out)
    top5_out = Path(args.top5_out)
    notes_out = Path(args.notes_out)

    raw = load_json(raw_path)
    deep = load_json(deep_path)
    if not isinstance(raw, list):
        raise TypeError(f"Expected {raw_path} to contain a list")
    if not isinstance(deep, list):
        raise TypeError(f"Expected {deep_path} to contain a list")

    raw_index = unique_pr_index(raw, deep)
    buckets = build_engineer_buckets(raw, deep)
    feature_space = build_feature_spaces(buckets, raw_index)
    ranked = score_engineers(buckets, feature_space)
    top5 = build_top5_summary(ranked)

    engineers_out.write_text(json.dumps(ranked, indent=2, sort_keys=True), encoding="utf-8")
    top5_out.write_text(json.dumps(top5, indent=2, sort_keys=True), encoding="utf-8")
    write_scoring_notes(notes_out)

    summary = {
        "engineers_count": len(ranked),
        "top5_count": len(top5),
        "engineers_out": str(engineers_out),
        "top5_out": str(top5_out),
        "notes_out": str(notes_out),
    }
    print(json.dumps(summary, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
