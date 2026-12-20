"""The public example contains no provider data or links."""

import asyncio
from collections import Counter

from benchmarks.cv_compare import profiles
from benchmarks.cv_demo import fictional_pool
from jobslug.ranking import rank_jobs


def test_offline_profile_switch_includes_repeated_ids_and_uncertain_variants():
    snap = asyncio.run(fictional_pool())
    assert snap.source == "demo" and snap.coverage.rows == 6
    assert snap.coverage.distinct_ids == 5 and snap.coverage.display_groups == 4
    assert all(job.jobDetailUrl is None for job in snap.jobs)
    assert len(next(job.sources for job in snap.jobs if job.jobId == "B")) == 2
    expected = {
        "discovery": ["A", "B", "C"],
        "backend_4y": ["A", "B", "C"],
        "java_4y": ["C", "A", "B"],
        "quant_4y": ["B", "A", "C"],
        "backend_2y": ["C"],
    }
    assert expected.keys() == profiles().keys()
    for name, opts in profiles().items():
        result = rank_jobs(snap, opts)
        assert result["shortlist"] == expected[name]
        assert result["variants"] == {"C": ["C2"]}
        assert result["needs_review"] == ["D"]
        assert result["excluded"] == (["A", "B"] if name == "backend_2y" else [])
        assert Counter(c["evidence_scope"] for c in result["jobs"].values()) == {"summary_only": 5}
