"""Pair two local rankers on one fresh snapshot. No search or credential access.

Pass an installed, trusted baseline interpreter with --baseline-python and a
Jobslug search snapshot on stdin. The child runs only the rank command.
The output contains aggregate observations, never titles, links or CVs.
"""

import argparse
import json
import subprocess
import sys
from collections import Counter
from pathlib import Path

from jobslug import __version__
from jobslug.contracts import read_json
from jobslug.profile import Options
from jobslug.ranking import rank_jobs
from jobslug.search import Snapshot


def baseline(interpreter: Path, snapshot: Snapshot, options: Options | None = None):
    command = [str(interpreter.absolute()), "-I", "-B", "-m", "jobslug"]

    def run(arg, payload=b""):
        result = subprocess.run(
            [*command, arg],
            input=payload,
            env={"PYTHONUTF8": "1"},
            capture_output=True,
            timeout=20,
            check=False,
        )
        if result.returncode or result.stderr:
            raise ValueError("Baseline could not rank the supplied snapshot")
        return result.stdout

    version = run("--version").decode().strip()
    local = options.model_dump_json(exclude_defaults=True) if options else "{}"
    payload = ('{"snapshot":' + snapshot.model_dump_json() + ',"options":' + local + "}").encode()
    return version, read_json(run("rank", payload))


def city_verdict(job):
    return next(c["verdict"] for c in job["evidence"] if c["criterion"] == "location")


def counts(ranking):
    jobs = ranking["jobs"]
    representatives = ranking["shortlist"] + ranking["more"]
    variants = [i for group in ranking["variants"].values() for i in group]
    actual = representatives + variants + ranking["needs_review"] + ranking["excluded"]
    if Counter(actual) != Counter(jobs.keys()):
        raise ValueError("Incomplete or duplicated partition")
    return {
        "ids": len(jobs),
        "city_supported": sum(city_verdict(job) == "supported" for job in jobs.values()),
        "city_unresolved": sum(city_verdict(job) == "unknown" for job in jobs.values()),
        "role_fit": dict(Counter(job["role_fit"] for job in jobs.values())),
        "eligible_ids": len(representatives) + len(variants),
        "eligible_groups": len(representatives),
        "additional_variants": len(variants),
        "shortlist_groups": len(ranking["shortlist"]),
        "review_ids": len(ranking["needs_review"]),
        "excluded_ids": len(ranking["excluded"]),
        "id_ties_within_shortlist": sum(
            r["by"] == "stable_id_tie" and r["ahead_of"] in ranking["shortlist"]
            for r in ranking["ordering"]
        ),
    }


def compare(old, new):
    if (
        old["run_id"] != new["run_id"]
        or old["query"] != new["query"]
        or old["coverage"] != new["coverage"]
        or old["jobs"].keys() != new["jobs"].keys()
        or old["mode"] != "discovery"
        or new["mode"] != "discovery"
    ):
        raise ValueError("Both discovery results must use the same snapshot")
    transitions = Counter()
    for key, job in new["jobs"].items():
        before = old["jobs"][key]
        if job["decision"] != before["decision"]:
            transitions[f"{before['decision']}_to_{job['decision']}"] += 1
    queue = new["review_groups"]
    if Counter(k for g in queue for k in g) != Counter(new["needs_review"]):
        raise ValueError("Inconsistent review groups")
    return {
        "before": counts(old),
        "after": counts(new),
        "city_basis": dict(
            Counter(j["location_resolution"]["basis"] for j in new["jobs"].values())
        ),
        "role_families": dict(Counter(j["role_family"] for j in new["jobs"].values())),
        "review_groups": len(queue),
        "transitions": dict(transitions),
        "same_shortlist_in_order": old["shortlist"] == new["shortlist"],
        "retained_shortlist_ids": len(set(old["shortlist"]) & set(new["shortlist"])),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--baseline-python", type=Path, required=True)
    args = parser.parse_args()
    try:
        raw = sys.stdin.buffer.read(12_000_001)
        if len(raw) > 12_000_000:
            raise ValueError("Oversized snapshot")
        snapshot = Snapshot.model_validate(read_json(raw))
        version, old = baseline(args.baseline_python, snapshot)
        report = compare(old, rank_jobs(snapshot, Options()))
        print(
            json.dumps(
                {"baseline": version, "current": __version__, "comparison": report}, indent=2
            )
        )
    except Exception:
        parser.exit(2, "Comparison failed. Check the installed baseline and snapshot freshness.\n")


if __name__ == "__main__":
    main()
