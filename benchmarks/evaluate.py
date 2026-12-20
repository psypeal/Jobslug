"""A small, visible regression set, not an independent estimate of live performance."""

import asyncio
import json
from math import log2
from pathlib import Path
from statistics import mean

from jobslug.contracts import SearchQuery, normalize
from jobslug.liepin import PageData
from jobslug.profile import Options
from jobslug.ranking import rank_jobs
from jobslug.search import collect


def dcg(ids, grades):
    return sum((2 ** grades[k] - 1) / log2(i + 2) for i, k in enumerate(ids[:5]))


def representatives(order, groups):
    membership = {key: i for i, group in enumerate(groups) for key in group}
    first = {}
    for key in order:
        first.setdefault(membership[key], key)
    return list(first.values())[:5]


async def measure(case, *, require_explicit_city=True):
    rows = case["rows"]
    by_id = {r["job"]["jobId"]: r for r in rows}
    query = SearchQuery(**case["query"])
    if len(by_id) != len(rows) or query.max_pages != 1:
        raise ValueError("use one pre-deduplicated pool per example")
    if any(
        type(r["grade"]) is not int
        or not 0 <= r["grade"] <= 3
        or r["judgment"] not in {"eligible", "review", "conflict"}
        for r in rows
    ):
        raise ValueError("invalid reviewer label")
    grades = {k: r["grade"] if r["judgment"] == "eligible" else 0 for k, r in by_id.items()}

    async def fixture(_query, _number):
        # The ranker sees only postings, never relevance grades or reviewer decisions.
        return PageData([row["job"] for row in rows], "0")

    snapshot = await collect(query, fixture, source="demo")
    if snapshot.status != "bounded" or len(snapshot.jobs) != len(rows):
        raise ValueError("invalid listing in fixture")
    # The frozen labels in synthetic.json deliberately defer district-only
    # results. Keep that city requirement explicit for the historical suite.
    ranking = rank_jobs(
        snapshot, Options(**case["options"], require_explicit_city=require_explicit_city)
    )
    title_order = sorted(
        by_id, key=lambda i: normalize(query.jobName) not in normalize(by_id[i]["job"]["jobName"])
    )
    orders = {
        "first_seen": representatives(by_id, snapshot.groups),
        "literal_title": representatives(title_order, snapshot.groups),
        "jobslug": ranking["shortlist"],
    }
    ideal = dcg(
        representatives(sorted(grades, key=grades.get, reverse=True), snapshot.groups), grades
    )
    return {
        "case": case["name"],
        "ndcg_at_5": {
            name: dcg(order, grades) / ideal if ideal else None for name, order in orders.items()
        },
        "unsupported_in_shortlist": [
            key for key in ranking["shortlist"] if by_id[key]["judgment"] != "eligible"
        ],
        "deferred_eligible": [key for key in ranking["needs_review"] if grades[key] > 0],
        "orders": orders,
    }


async def evaluate(*, require_explicit_city=True):
    cases = json.loads(Path(__file__).with_name("synthetic.json").read_text(encoding="utf-8"))
    results = [await measure(case, require_explicit_city=require_explicit_city) for case in cases]
    scores = [r["ndcg_at_5"] for r in results if r["ndcg_at_5"]["jobslug"] is not None]
    empty = [r for r in results if r["ndcg_at_5"]["jobslug"] is None]
    return {
        "dataset": "synthetic development fixtures",
        "require_explicit_city": require_explicit_city,
        "scored_queries": len(scores),
        "mean_ndcg_at_5": {name: round(mean(s[name] for s in scores), 4) for name in scores[0]}
        if scores
        else {},
        "no_gain_queries": len(empty),
        "correct_abstentions": sum(not r["orders"]["jobslug"] for r in empty),
        "unsupported_in_shortlist": sum(len(r["unsupported_in_shortlist"]) for r in results),
        "cases": results,
    }


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--resolve-districts",
        action="store_true",
        help="Show differences from the original strict-city labels under the new default.",
    )
    args = parser.parse_args()
    print(
        json.dumps(
            asyncio.run(evaluate(require_explicit_city=not args.resolve_districts)),
            ensure_ascii=False,
            indent=2,
        )
    )
