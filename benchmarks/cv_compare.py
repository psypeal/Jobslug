"""Compare one search snapshot locally with fixed fictional backend CVs.

Only use a trusted, installed Jobslug as the baseline. Each invocation receives
the same validated snapshot on stdin. No search, account or credential access.
The output contains only aggregate counts and positions, no listing IDs.
"""

import argparse
import json
import sys
from collections import Counter
from pathlib import Path

from jobslug import __version__
from jobslug.contracts import read_json
from jobslug.profile import Education, Options, Period, Profile, Skill
from jobslug.ranking import rank_jobs
from jobslug.search import Snapshot

from .compare import baseline, counts


def profiles() -> dict[str, Options]:
    def candidate(key: str, specialty: str | None = None, months: int = 48) -> Options:
        facts = [Skill(name="后端开发", ref="W1")]
        if specialty:
            facts.append(Skill(name=specialty, ref="P1", months=36))
        return Options(
            cv=Profile(
                version="fictional-" + key,
                skills=facts,
                work=[Period(ref="W1", months=months, confirmed_total=True)],
                education=Education(degree="本科", ref="E1", confirmed_highest=True),
            )
        )

    return {
        "discovery": Options(),
        "backend_4y": candidate("backend_4y"),
        "java_4y": candidate("java_4y", "Java"),
        "quant_4y": candidate("quant_4y", "量化平台"),
        "backend_2y": candidate("backend_2y", months=24),
    }


def _summary(ranking):
    full = counts(ranking)
    return {
        k: full[k]
        for k in (
            "eligible_ids",
            "eligible_groups",
            "additional_variants",
            "review_ids",
            "excluded_ids",
            "id_ties_within_shortlist",
        )
    }


def measure(snapshot, options, old, new):
    """Compare employer/title groups and ID decisions independently."""
    group = {k: i for i, g in enumerate(snapshot.groups) for k in g}
    for result in (old, new):
        if (
            result["run_id"] != snapshot.run_id
            or result["query"] != snapshot.query.model_dump()
            or result["source"] != snapshot.source
            or result["coverage"] != snapshot.coverage.model_dump()
            or result["jobs"].keys() != group.keys()
            or result["mode"] != ("cv" if options.cv else "discovery")
            or result["cv_version"] != (options.cv.version if options.cv else None)
        ):
            raise ValueError("Expected the same snapshot and profile")
        visible = result["shortlist"] + result["more"]
        if len({group[k] for k in visible}) != len(visible) or any(
            rep not in visible or group[rep] != group[k]
            for rep, variants in result["variants"].items()
            for k in variants
        ):
            raise ValueError("Unexpected grouping")

    previous = {group[k]: i for i, k in enumerate(old["shortlist"] + old["more"], 1)}
    positions = [previous.get(group[k]) for k in new["shortlist"]]
    jobs = new["jobs"]
    return {
        "before": _summary(old),
        "after": _summary(new),
        "changed_decisions": sum(
            item["decision"] != old["jobs"][k]["decision"] for k, item in jobs.items()
        ),
        "new_shortlist_in_previous_group_positions": positions,
        "same_representatives_in_order": old["shortlist"] == new["shortlist"],
        "shortlist_alignment": dict(
            Counter(jobs[k]["cv_alignment"]["level"] for k in new["shortlist"] if options.cv)
        ),
        "first_difference": new["ordering"][0]["by"] if new["ordering"] else None,
    }


def compare_profiles(snapshot: Snapshot, interpreter: Path):
    results = {}
    versions = set()
    for name, options in profiles().items():
        current = rank_jobs(snapshot, options)
        version, prior = baseline(interpreter, snapshot, options)
        versions.add(version)
        results[name] = measure(snapshot, options, prior, current)
    if len(versions) != 1:
        raise ValueError("Baseline changed during comparison")
    return {"baseline": versions.pop(), "current": __version__, "profiles": results}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--baseline-python", type=Path, required=True)
    args = parser.parse_args()
    try:
        raw = sys.stdin.buffer.read(12_000_001)
        if len(raw) > 12_000_000:
            raise ValueError("Oversized snapshot")
        snapshot = Snapshot.model_validate(read_json(raw))
        print(json.dumps(compare_profiles(snapshot, args.baseline_python), indent=2))
    except Exception:
        parser.exit(2, "CV comparison failed. Check the baseline and snapshot freshness.\n")


if __name__ == "__main__":
    main()
