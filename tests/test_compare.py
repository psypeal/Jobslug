"""Same-snapshot measurements, no provider credentials or listing exports."""

import asyncio
import copy
import json
import subprocess
import sys

import pytest

from benchmarks.compare import compare, counts
from jobslug.contracts import SearchQuery
from jobslug.liepin import PageData
from jobslug.profile import Options
from jobslug.ranking import rank_jobs
from jobslug.search import collect


def sample():
    async def read(query, page):
        return PageData(
            [
                {
                    "jobName": "后端开发",
                    "jobId": str(i),
                    "location": city,
                    "company": "PrivateLabel",
                }
                for i, city in enumerate(["上海", "徐汇区", "普陀区"])
            ],
            "0",
        )

    return asyncio.run(
        collect(SearchQuery(jobName="后端开发", address="上海", max_pages=1), read, source="demo")
    )


def test_same_pool_preserves_unresolved_variants_and_counts_separately():
    snap = sample()
    strict = rank_jobs(snap, Options(require_explicit_city=True))
    resolved = rank_jobs(snap, Options())
    report = compare(strict, resolved)
    assert report["before"]["eligible_ids"] == 1
    assert report["after"]["eligible_ids"] == 2
    assert report["after"]["additional_variants"] == 1
    assert report["same_shortlist_in_order"]
    assert report["after"]["eligible_groups"] == report["before"]["eligible_groups"] == 1
    assert report["transitions"] == {"needs_review_to_discovery": 1}
    assert report["review_groups"] == 1
    assert "PrivateLabel" not in json.dumps(report)


def test_inconsistent_comparisons_are_rejected():
    first = rank_jobs(sample(), Options())
    second = rank_jobs(sample(), Options())
    with pytest.raises(ValueError, match="same snapshot"):
        compare(first, second)
    bad = copy.deepcopy(first)
    bad["review_groups"] = []
    with pytest.raises(ValueError, match="review groups"):
        compare(first, bad)
    bad = copy.deepcopy(first)
    bad["variants"] = {}
    with pytest.raises(ValueError, match="partition"):
        counts(bad)


def test_comparison_cli_uses_a_local_rank_process_without_returning_listings():
    snap = sample()
    proc = subprocess.run(
        [sys.executable, "-m", "benchmarks.compare", "--baseline-python", sys.executable],
        input=snap.model_dump_json(),
        text=True,
        capture_output=True,
        timeout=15,
        env={"PYTHONUTF8": "1"},
    )
    assert proc.returncode == 0 and not proc.stderr
    assert "PrivateLabel" not in proc.stdout and snap.run_id not in proc.stdout
    out = json.loads(proc.stdout)
    assert out["comparison"]["before"] == out["comparison"]["after"]
    assert out["comparison"]["transitions"] == {}
