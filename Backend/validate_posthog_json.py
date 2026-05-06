#!/usr/bin/env python3

from __future__ import annotations

import argparse
import json
import statistics
from collections import Counter, defaultdict
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Tuple


DEFAULT_RAW = "raw_prs.json"
DEFAULT_DEEP = "deep_prs.json"

RAW_REQUIRED_FIELDS = [
    "number",
    "url",
    "author",
    "title",
    "body",
    "state",
    "merged",
    "created_at",
    "updated_at",
    "closed_at",
    "merged_at",
    "labels",
    "provisional_score",
    "selected_for_deep_dive",
]

DEEP_REQUIRED_FIELDS = [
    "number",
    "url",
    "author",
    "title",
    "body",
    "state",
    "merged",
    "created_at",
    "updated_at",
    "closed_at",
    "merged_at",
    "labels",
    "provisional_score",
    "selected_for_deep_dive",
    "files_changed",
    "additions",
    "deletions",
    "changed_files",
    "commits",
    "reviews",
    "review_comments",
    "issue_comments",
    "requested_reviewers",
    "linked_issues",
    "review_count",
    "comment_count",
]

CRITICAL_RAW_FIELDS = [
    "number",
    "url",
    "author",
    "title",
    "created_at",
    "merged",
    "provisional_score",
    "selected_for_deep_dive",
]

CRITICAL_DEEP_FIELDS = [
    "number",
    "url",
    "author",
    "title",
    "created_at",
    "merged",
    "provisional_score",
    "selected_for_deep_dive",
    "files_changed",
    "review_count",
    "comment_count",
]


def load_json(path: Path) -> Any:
    if not path.exists():
        raise FileNotFoundError(f"Missing file: {path}")
    with path.open("r", encoding="utf-8") as f:
        return json.load(f)


def is_nullish(value: Any) -> bool:
    return value is None or value == "" or value == [] or value == {}


def pct(numerator: int, denominator: int) -> float:
    return 0.0 if denominator == 0 else (numerator / denominator) * 100.0


def safe_median(values: List[float]) -> Optional[float]:
    if not values:
        return None
    return float(statistics.median(values))


def safe_mean(values: List[float]) -> Optional[float]:
    if not values:
        return None
    return float(statistics.mean(values))


def summarize_missing(records: List[dict], fields: List[str]) -> Dict[str, int]:
    out = {}
    for field in fields:
        out[field] = sum(1 for r in records if field not in r or is_nullish(r.get(field)))
    return out


def summarize_field_types(records: List[dict], field: str) -> Counter:
    c = Counter()
    for r in records:
        v = r.get(field)
        c[type(v).__name__] += 1
    return c


def duplicate_numbers(records: List[dict]) -> List[int]:
    counts = Counter(r.get("number") for r in records if "number" in r)
    return sorted([n for n, c in counts.items() if c > 1 and n is not None])


def build_index(records: List[dict]) -> Dict[int, dict]:
    idx = {}
    for r in records:
        n = r.get("number")
        if isinstance(n, int):
            idx[n] = r
    return idx


def quantiles(values: List[float]) -> Dict[str, Optional[float]]:
    if not values:
        return {"min": None, "p25": None, "median": None, "p75": None, "p90": None, "max": None}
    vals = sorted(values)
    def q(p: float) -> float:
        if len(vals) == 1:
            return float(vals[0])
        k = (len(vals) - 1) * p
        f = int(k)
        c = min(f + 1, len(vals) - 1)
        if f == c:
            return float(vals[f])
        return float(vals[f] * (c - k) + vals[c] * (k - f))
    return {
        "min": float(vals[0]),
        "p25": q(0.25),
        "median": q(0.50),
        "p75": q(0.75),
        "p90": q(0.90),
        "max": float(vals[-1]),
    }


def validate_raw(raw: List[dict], deep: List[dict]) -> Dict[str, Any]:
    report: Dict[str, Any] = {}

    report["count"] = len(raw)
    report["expected_deep_count"] = 400
    report["unique_pr_numbers"] = len({r.get("number") for r in raw if isinstance(r.get("number"), int)})
    report["duplicate_pr_numbers"] = duplicate_numbers(raw)
    report["required_fields_missing"] = {f: sum(1 for r in raw if f not in r) for f in RAW_REQUIRED_FIELDS}
    report["critical_missing"] = summarize_missing(raw, CRITICAL_RAW_FIELDS)

    # Logical consistency checks
    merged_flag_mismatch = []
    deep_flag_mismatch = []
    for r in raw:
        merged = r.get("merged")
        merged_at = r.get("merged_at")
        if merged is True and is_nullish(merged_at):
            merged_flag_mismatch.append(r.get("number"))
        if merged is False and not is_nullish(merged_at):
            merged_flag_mismatch.append(r.get("number"))
        if r.get("selected_for_deep_dive") is True:
            deep_flag_mismatch.append(r.get("number"))

    report["merged_flag_mismatch_count"] = len(merged_flag_mismatch)
    report["merged_flag_mismatch_examples"] = merged_flag_mismatch[:20]

    deep_numbers = {r.get("number") for r in deep if isinstance(r.get("number"), int)}
    raw_numbers = {r.get("number") for r in raw if isinstance(r.get("number"), int)}
    deep_missing_from_raw = sorted(n for n in deep_numbers if n not in raw_numbers)
    report["deep_missing_from_raw_count"] = len(deep_missing_from_raw)
    report["deep_missing_from_raw_examples"] = deep_missing_from_raw[:20]

    raw_selected = [r.get("number") for r in raw if r.get("selected_for_deep_dive") is True]
    report["raw_selected_count"] = len(raw_selected)
    report["raw_selected_equals_deep_count"] = len(raw_selected) == len(deep_numbers)
    report["raw_selected_in_deep_missing_count"] = len([n for n in raw_selected if n not in deep_numbers])

    # Distributions
    authors = Counter(r.get("author") or "<missing>" for r in raw)
    top_authors = authors.most_common(10)
    report["top_authors_by_pr_count"] = top_authors

    provisional_scores = [float(r.get("provisional_score", 0.0) or 0.0) for r in raw]
    report["provisional_score"] = quantiles(provisional_scores)

    merged_created = []
    for r in raw:
        if r.get("merged") is True and r.get("merged_at"):
            # rough age proxy: just count whether merged_at exists; no datetime parsing needed
            merged_created.append(1.0)
    report["merged_pr_count"] = int(sum(merged_created))

    # Basic coverage notes
    report["author_missing_count"] = sum(1 for r in raw if is_nullish(r.get("author")))
    report["title_missing_count"] = sum(1 for r in raw if is_nullish(r.get("title")))
    report["created_at_missing_count"] = sum(1 for r in raw if is_nullish(r.get("created_at")))

    return report


def validate_deep(raw: List[dict], deep: List[dict]) -> Dict[str, Any]:
    report: Dict[str, Any] = {}
    report["count"] = len(deep)
    report["expected_count"] = 400
    report["unique_pr_numbers"] = len({r.get("number") for r in deep if isinstance(r.get("number"), int)})
    report["duplicate_pr_numbers"] = duplicate_numbers(deep)
    report["required_fields_missing"] = {f: sum(1 for r in deep if f not in r) for f in DEEP_REQUIRED_FIELDS}
    report["critical_missing"] = summarize_missing(deep, CRITICAL_DEEP_FIELDS)

    # Consistency with raw
    raw_by_number = build_index(raw)
    not_in_raw = [r.get("number") for r in deep if r.get("number") not in raw_by_number]
    report["not_in_raw_count"] = len(not_in_raw)
    report["not_in_raw_examples"] = not_in_raw[:20]

    selected_false = [r.get("number") for r in deep if r.get("selected_for_deep_dive") is not True]
    report["selected_false_count"] = len(selected_false)
    report["selected_false_examples"] = selected_false[:20]

    # Type sanity
    report["types"] = {
        "files_changed": dict(summarize_field_types(deep, "files_changed")),
        "review_count": dict(summarize_field_types(deep, "review_count")),
        "comment_count": dict(summarize_field_types(deep, "comment_count")),
        "provisional_score": dict(summarize_field_types(deep, "provisional_score")),
    }

    # Distribution sanity checks
    review_counts = [int(r.get("review_count", 0) or 0) for r in deep]
    comment_counts = [int(r.get("comment_count", 0) or 0) for r in deep]
    files_changed = [int(r.get("files_changed", 0) or 0) for r in deep]
    provisional_scores = [float(r.get("provisional_score", 0.0) or 0.0) for r in deep]

    report["review_count_distribution"] = quantiles([float(x) for x in review_counts])
    report["comment_count_distribution"] = quantiles([float(x) for x in comment_counts])
    report["files_changed_distribution"] = quantiles([float(x) for x in files_changed])
    report["provisional_score_distribution"] = quantiles(provisional_scores)

    report["zero_review_count"] = sum(1 for x in review_counts if x == 0)
    report["zero_comment_count"] = sum(1 for x in comment_counts if x == 0)
    report["zero_files_changed_count"] = sum(1 for x in files_changed if x == 0)

    # Top deep PRs by provisional score
    top_deep = sorted(
        deep,
        key=lambda r: (
            float(r.get("provisional_score", 0.0) or 0.0),
            int(r.get("review_count", 0) or 0),
            int(r.get("comment_count", 0) or 0),
            int(r.get("files_changed", 0) or 0),
        ),
        reverse=True,
    )[:10]
    report["top_deep_prs"] = [
        {
            "number": r.get("number"),
            "author": r.get("author"),
            "title": r.get("title"),
            "score": r.get("provisional_score"),
            "review_count": r.get("review_count"),
            "comment_count": r.get("comment_count"),
            "files_changed": r.get("files_changed"),
            "url": r.get("url"),
        }
        for r in top_deep
    ]

    return report


def build_human_summary(raw_report: Dict[str, Any], deep_report: Dict[str, Any]) -> str:
    lines: List[str] = []
    lines.append("POSTHOG GITHUB DATA VALIDATION REPORT")
    lines.append("=" * 44)
    lines.append("")

    lines.append("RAW FILE")
    lines.append(f"- PR count: {raw_report.get('count')}")
    lines.append(f"- Unique PR numbers: {raw_report.get('unique_pr_numbers')}")
    lines.append(f"- Duplicate PR numbers: {len(raw_report.get('duplicate_pr_numbers', []))}")
    lines.append(f"- Author missing: {raw_report.get('author_missing_count')}")
    lines.append(f"- Title missing: {raw_report.get('title_missing_count')}")
    lines.append(f"- Created_at missing: {raw_report.get('created_at_missing_count')}")
    lines.append(f"- Merged flag mismatch: {raw_report.get('merged_flag_mismatch_count')}")
    lines.append(f"- Selected for deep dive in raw: {raw_report.get('raw_selected_count')}")
    lines.append("")

    lines.append("DEEP FILE")
    lines.append(f"- PR count: {deep_report.get('count')}")
    lines.append(f"- Unique PR numbers: {deep_report.get('unique_pr_numbers')}")
    lines.append(f"- Duplicate PR numbers: {len(deep_report.get('duplicate_pr_numbers', []))}")
    lines.append(f"- Missing from raw: {deep_report.get('not_in_raw_count')}")
    lines.append(f"- selected_for_deep_dive false count: {deep_report.get('selected_false_count')}")
    lines.append(f"- Zero review_count: {deep_report.get('zero_review_count')}")
    lines.append(f"- Zero comment_count: {deep_report.get('zero_comment_count')}")
    lines.append(f"- Zero files_changed: {deep_report.get('zero_files_changed_count')}")
    lines.append("")

    lines.append("TOP DEEP PRS BY PROVISIONAL SCORE")
    for r in deep_report.get("top_deep_prs", [])[:10]:
        lines.append(
            f"- #{r['number']} | score={r['score']} | reviews={r['review_count']} | comments={r['comment_count']} | files={r['files_changed']} | {r['title']}"
        )
    lines.append("")

    lines.append("PERCENTILE SNAPSHOT")
    lines.append(f"- Raw provisional score: {raw_report.get('provisional_score')}")
    lines.append(f"- Deep provisional score: {deep_report.get('provisional_score_distribution')}")
    lines.append(f"- Deep review_count: {deep_report.get('review_count_distribution')}")
    lines.append(f"- Deep comment_count: {deep_report.get('comment_count_distribution')}")
    lines.append(f"- Deep files_changed: {deep_report.get('files_changed_distribution')}")

    return "\n".join(lines)


def main() -> None:
    parser = argparse.ArgumentParser(description="Validate PostHog GitHub JSON outputs.")
    parser.add_argument("--raw", default=DEFAULT_RAW, help="Path to raw_prs.json")
    parser.add_argument("--deep", default=DEFAULT_DEEP, help="Path to deep_prs.json")
    parser.add_argument("--out-prefix", default="validation_report", help="Output prefix for report files")
    args = parser.parse_args()

    raw_path = Path(args.raw)
    deep_path = Path(args.deep)
    out_prefix = Path(args.out_prefix)

    raw = load_json(raw_path)
    deep = load_json(deep_path)

    if not isinstance(raw, list):
        raise TypeError(f"Expected {raw_path} to contain a list, got {type(raw)}")
    if not isinstance(deep, list):
        raise TypeError(f"Expected {deep_path} to contain a list, got {type(deep)}")

    raw_report = validate_raw(raw, deep)
    deep_report = validate_deep(raw, deep)

    overall = {
        "raw_file": str(raw_path),
        "deep_file": str(deep_path),
        "raw_count": raw_report["count"],
        "deep_count": deep_report["count"],
        "raw_ok": raw_report["count"] > 0,
        "deep_ok": deep_report["count"] == 400,
        "raw_duplicate_numbers": len(raw_report["duplicate_pr_numbers"]) == 0,
        "deep_duplicate_numbers": len(deep_report["duplicate_pr_numbers"]) == 0,
        "deep_subset_of_raw": deep_report["not_in_raw_count"] == 0,
        "deep_selected_flags_ok": deep_report["selected_false_count"] == 0,
        "merged_flag_consistency_ok": raw_report["merged_flag_mismatch_count"] == 0,
    }

    report = {
        "overall": overall,
        "raw": raw_report,
        "deep": deep_report,
    }

    json_path = out_prefix.with_suffix(".json")
    txt_path = out_prefix.with_suffix(".txt")

    json_path.write_text(json.dumps(report, indent=2, sort_keys=True), encoding="utf-8")
    txt_path.write_text(build_human_summary(raw_report, deep_report), encoding="utf-8")

    print(json.dumps(overall, indent=2, sort_keys=True))
    print(f"Wrote: {json_path}")
    print(f"Wrote: {txt_path}")


if __name__ == "__main__":
    main()
