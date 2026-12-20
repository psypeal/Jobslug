"""Evaluate every source ID before choosing representatives for display."""

import time
from collections import Counter
from dataclasses import asdict, dataclass
from itertools import pairwise
from typing import Any, Literal

from .contracts import TTL, Job, JobslugError, normalize
from .criteria import Check, education, experience, location, role, salary
from .details import Detail, has_both_sections
from .evidence import Alignment, alignment, skills, verify_notes
from .geography import Place, resolve_location
from .profile import Assessment, Options
from .roles import Role
from .search import Snapshot

Decision = Literal["supported", "discovery", "needs_review", "excluded"]
_SIGNALS = {"supported": 0, "unknown": 1, "conflict": 2}


@dataclass
class Result:
    job: Job
    role: Role
    place: Place
    decision: Decision
    checks: list[Check]
    preferences: tuple[int, ...]
    cv_alignment: Alignment | None
    direct_evidence: int
    detail: Detail | None

    def missing_text(self, options: Options) -> bool:
        """An unread title must not outrank inspected alternatives during review."""
        return options.detail_mode and not has_both_sections(self.job)

    def sort_key(self, ordered: bool) -> tuple[int, tuple[int, ...], int, int, int, str]:
        soft = (
            self.preferences if ordered else (-self.preferences.count(0), self.preferences.count(2))
        )
        # The same evidence orders the separate review queue. Counting gaps
        # would reward a short or incomplete posting for omitting conditions.
        role_priority = (
            0
            if self.role.fit == "direct"
            else 1
            if self.role.fit == "adjacent"
            else 2
            if self.role.family == "development"
            else 3
        )
        return (
            role_priority,
            soft,
            self.cv_alignment.priority if self.cv_alignment else 0,
            -self.direct_evidence,
            -int(self.role.corroborated),
            self.job.jobId,
        )

    def compared_with(self, other: "Result", options: Options) -> dict[str, Any]:
        """Report the first decisive difference, including purely administrative ties."""
        here = self.sort_key(options.ordered)
        there = other.sort_key(options.ordered)
        reason: dict[str, Any] = {"jobId": self.job.jobId, "ahead_of": other.job.jobId}
        if self.missing_text(options) != other.missing_text(options):
            return reason | {"by": "detail_evidence", "values": [True, False]}
        if here[0] != there[0]:
            if self.role.fit == other.role.fit:
                return reason | {
                    "by": "role_family",
                    "values": [self.role.family, other.role.family],
                }
            return reason | {"by": "role_fit", "values": [self.role.fit, other.role.fit]}
        if here[1] != there[1]:
            offset = next(
                i for i, (a, b) in enumerate(zip(here[1], there[1], strict=True)) if a != b
            )
            if options.ordered:
                verdicts = {v: k for k, v in _SIGNALS.items()}
                return reason | {
                    "by": "preference",
                    "criterion": options.preferences[offset],
                    "values": [verdicts[here[1][offset]], verdicts[there[1][offset]]],
                }
            return reason | {
                "by": "more_supported" if offset == 0 else "fewer_conflicts",
                "values": [abs(here[1][offset]), abs(there[1][offset])],
            }
        if here[2] != there[2]:
            assert self.cv_alignment and other.cv_alignment
            return reason | {
                "by": "cv_alignment",
                "values": [self.cv_alignment.level, other.cv_alignment.level],
                "criteria": [m.criterion for m in self.cv_alignment.matches],
            }
        if here[3] != there[3]:
            return reason | {
                "by": "direct_evidence",
                "values": [self.direct_evidence, other.direct_evidence],
            }
        if here[4] != there[4]:
            return reason | {
                "by": "title_and_duties",
                "values": [self.role.corroborated, other.role.corroborated],
            }
        return reason | {"by": "stable_id_tie"}

    def card(self) -> dict[str, Any]:
        # The caller already has the snapshot. Include original fields needed
        # to read a card without copying the full posting or CV into the answer.
        return {
            **self.job.model_dump(exclude={"description", "requirements", "differences"}),
            "detail_observation": self.detail.model_dump(
                include={"status", "location", "next_heading"}
            )
            if self.detail
            else None,
            "evidence_scope": (
                "includes_job_text"
                if any(
                    (value or "").strip() for value in (self.job.description, self.job.requirements)
                )
                else "summary_only"
            ),
            "changed_fields": sorted({k for diff in self.job.differences for k in diff.changes}),
            "decision": self.decision,
            "role_fit": self.role.fit,
            "role_family": self.role.family,
            "role_corroborated": self.role.corroborated,
            "location_resolution": self.place.public(),
            "preference_verdicts": [c.verdict for c in self.checks if c.kind == "preference"],
            "cv_alignment": asdict(self.cv_alignment) if self.cv_alignment else None,
            "direct_evidence": self.direct_evidence,
            "evidence": [asdict(c) for c in self.checks],
        }


def _detail_checks(job: Job, detail: Detail | None, place: Place, city: str) -> list[Check]:
    checks: list[Check] = []
    if detail and detail.status != "complete":
        reasons = {
            "transient": "Both sections were observed, but the page did not remain readable.",
            "partial": "The detail was incomplete. No partial text used.",
            "unavailable": "The detail was unavailable. Confirm the original posting.",
        }
        checks.append(
            Check("detail", "unknown", "jobDetailUrl", job.jobDetailUrl, reasons[detail.status])
        )
    elif not has_both_sections(job):
        checks.append(
            Check(
                "detail",
                "unknown",
                "jobDetailUrl",
                job.jobDetailUrl,
                "Duties and requirements must both be available for this comparison.",
            )
        )
    if detail and detail.location and normalize(detail.location) != normalize(job.location or ""):
        other = resolve_location(detail.location, city)
        if (
            not place.city
            or other.city != place.city
            or (other.district and place.district and other.district != place.district)
        ):
            checks.append(
                Check(
                    "detail_location",
                    "unknown",
                    "detail_observation.location",
                    detail.location,
                    "Check the different locations in the summary and the detail.",
                )
            )
    return checks


def _assess(
    snap: Snapshot, job: Job, options: Options, notes: Assessment, detail: Detail | None
) -> Result:
    if detail:
        job = detail.bind(job)
    verify_notes(job, notes)
    match, why = role(job, snap.query.jobName, notes.role, options.allow_adjacent, options.cv)
    place, where = location(job, snap.query.address, options.require_explicit_city)
    checks = [why, where]
    if options.detail_mode:
        checks.extend(_detail_checks(job, detail, place, snap.query.address))
    if options.min_salary:
        checks.append(salary(job, options.min_salary))
    skill_checks = skills(job, notes, options, trust_title=match.fit != "uncertain")
    if options.cv:
        for comparison in (experience, education):
            if comparison is education and any(
                c.criterion == "education_consistency"
                and c.verdict == "unknown"
                and c.field == "requirements"
                for c in skill_checks
            ):
                # Neither of two inconsistent education minima is authoritative.
                continue
            if (check := comparison(job, options.cv)) is not None:
                checks.append(check)
    checks.extend(skill_checks)
    if not job.jobDetailUrl and snap.source == "liepin":
        checks.append(
            Check("link", "unknown", "jobDetailUrl", None, "Original Liepin link unavailable.")
        )
    if job.differences:
        checks.append(
            Check(
                "identity",
                "unknown",
                "jobId",
                job.jobId,
                "Observations disagree. Review both source positions.",
            )
        )
    if options.cv and not any(c.verdict == "supported" and c.cv_refs for c in checks):
        checks.append(
            Check(
                "cv_evidence",
                "unknown",
                "jobId",
                job.jobId,
                "No positive comparison with a cited CV fact.",
            )
        )

    hard = {c.verdict for c in checks if c.kind == "hard"}
    decision: Decision
    if job.differences:
        decision = "needs_review"
    elif "conflict" in hard:
        decision = "excluded"
    elif "unknown" in hard:
        decision = "needs_review"
    else:
        decision = "supported" if options.cv else "discovery"

    prefs = tuple(_SIGNALS[c.verdict] for c in checks if c.kind == "preference")
    # Only distinct original brief criteria count. Incidental skill mentions,
    # repeated words and longer job descriptions earn no points.
    brief = {normalize(x) for x in options.must_have + options.preferences}
    if place.basis == "explicit_city":
        brief.add("location")
    if options.min_salary:
        brief.add("salary")
    verified = {
        normalize(c.criterion)
        for c in checks
        if c.kind != "supporting" and c.verdict == "supported" and normalize(c.criterion) in brief
    }
    if why.verdict == "supported" and not notes.role and (not options.cv or why.cv_refs):
        verified.add("role")
    specialty = alignment(job, snap.query.jobName, skill_checks, options)
    return Result(job, match, place, decision, checks, prefs, specialty, len(verified), detail)


def rank_jobs(snapshot: Snapshot, options: Options) -> dict[str, Any]:
    """Purely local. No client, file reads, language model or credential access."""
    if not 0 <= time.time() - snapshot.created_at < TTL:
        raise JobslugError("expired_run")
    notes = {a.jobId: a for a in options.assessments}
    details = {d.jobId: d for d in options.details}
    if (notes.keys() | details.keys()) - {j.jobId for j in snapshot.jobs}:
        raise JobslugError("unknown_job")
    if details:
        links = Counter(job.jobDetailUrl for job in snapshot.jobs)
        if any(links[d.jobDetailUrl] != 1 for d in details.values()):
            raise JobslugError("detail_mismatch")
    assessed = {
        j.jobId: _assess(
            snapshot,
            j,
            options,
            notes.get(j.jobId, Assessment(jobId=j.jobId)),
            details.get(j.jobId),
        )
        for j in snapshot.jobs
    }
    ordered = sorted(
        (r for r in assessed.values() if r.decision in ("supported", "discovery")),
        key=lambda r: r.sort_key(options.ordered),
    )
    member_to_group = {k: group[0] for group in snapshot.groups for k in group}
    representatives: dict[str, str] = {}
    variants: dict[str, list[str]] = {}
    for r in ordered:
        key = r.job.jobId
        best = representatives.setdefault(member_to_group[key], key)
        if key != best:
            variants.setdefault(best, []).append(key)
    visible = list(representatives.values())
    # Uncertain variants stay out of supported groups. For review, keep
    # one queue entry per employer and title with all its unresolved IDs.
    review: dict[str, list[str]] = {}
    for item in sorted(
        (r for r in assessed.values() if r.decision == "needs_review"),
        key=lambda r: (r.missing_text(options), r.sort_key(options.ordered)),
    ):
        key = item.job.jobId
        review.setdefault(member_to_group[key], []).append(key)
    return {
        "run_id": snapshot.run_id,
        "source": snapshot.source,
        "mode": "cv" if options.cv else "discovery",
        "cv_version": options.cv.version if options.cv else None,
        "query": snapshot.query.model_dump(),
        "status": snapshot.status,
        "coverage": snapshot.coverage.model_dump(),
        "details_required": options.detail_mode,
        "shortlist": visible[: options.limit],
        "ordering": [
            assessed[a].compared_with(assessed[b], options)
            for a, b in pairwise(visible[: options.limit + 1])
        ],
        "more": visible[options.limit :],
        "variants": variants,
        "needs_review": sorted(k for k, v in assessed.items() if v.decision == "needs_review"),
        "review_groups": list(review.values()),
        "review_ordering": [
            assessed[a[0]].compared_with(assessed[b[0]], options)
            for a, b in pairwise(review.values())
        ],
        "excluded": sorted(k for k, v in assessed.items() if v.decision == "excluded"),
        "preference_order": options.preferences,
        "ordered": options.ordered,
        "jobs": {k: assessed[k].card() for k in sorted(assessed)},
    }
