"""Local comparisons. Only explicit contradictions can exclude an applicant's lead."""

import re
from dataclasses import dataclass
from dataclasses import field as dc_field
from decimal import Decimal
from typing import Literal

from .contracts import Job, normalize
from .geography import Place, city_name, resolve_location
from .profile import Duration, Profile, RoleNote, SalaryFloor, duration
from .roles import Role, backend_query, classify_role

Verdict = Literal["supported", "unknown", "conflict"]


@dataclass(frozen=True)
class Check:
    criterion: str
    verdict: Verdict
    field: str
    job_value: str | None
    reason: str
    cv_refs: list[str] = dc_field(default_factory=list)
    kind: Literal["hard", "preference", "supporting"] = "hard"


def role(
    job: Job, query: str, note: RoleNote | None, allow_adjacent: bool, cv: Profile | None
) -> tuple[Role, Check]:
    match = classify_role(job, query, note)
    fit, reason = match.fit, match.reason
    if fit == "adjacent" and not allow_adjacent:
        reason = "Adjacent roles require explicit opt-in."
    verdict: Verdict = (
        "conflict"
        if fit == "unrelated"
        else "supported"
        if fit == "direct" or (fit == "adjacent" and allow_adjacent)
        else "unknown"
    )
    refs: list[str] = []
    if cv and fit == "direct":
        refs = sorted(
            {
                fact.ref
                for name in {f.name for f in cv.skills}
                if normalize(name) == normalize(query)
                or (backend_query(query) and backend_query(name))
                for fact in cv.evidenced(name)
            }
        )
    return match, Check("role", verdict, match.field, match.quote, reason, refs)


def location(job: Job, city: str, require_explicit: bool = False) -> tuple[Place, Check]:
    place = resolve_location(job.location, city)
    verdict: Verdict = "unknown"
    if place.basis == "ambiguous":
        reason = f"{place.district} has multiple possible cities. Confirm which one."
    elif place.basis == "conflicting":
        reason = "The location contains inconsistent or multiple place names."
    elif place.basis == "district" and require_explicit:
        reason = "The brief requires an explicit city. Only the district is listed."
    elif place.city is None:
        reason = "Confirm the city. Search filters alone do not establish it."
    elif place.city != city_name(city):
        if place.basis == "explicit_city":
            verdict = "conflict"
            reason = "The listing names a different city."
        else:
            reason = f"{place.district} maps to {place.city}. Verify the apparent mismatch."
    else:
        verdict = "supported"
        reason = (
            f"Mapped {place.district} to {place.city}. The city was inferred."
            if place.basis == "district"
            else "The listing names the requested city."
        )
    return place, Check("location", verdict, "location", job.location, reason)


def years_minimum(
    criterion: str, field_name: str, source: str, minimum: int, known: Duration
) -> Check:
    if known.months is None:
        return Check(
            criterion,
            "unknown",
            field_name,
            source,
            f"Confirm at least {minimum} months of {criterion}.",
        )
    if known.months >= minimum:
        return Check(
            criterion,
            "supported",
            field_name,
            source,
            f"{known.months} evidenced months meet the {minimum}-month minimum.",
            known.refs,
        )
    if known.complete:
        return Check(
            criterion,
            "conflict",
            field_name,
            source,
            f"{known.months} confirmed months fall below {minimum}.",
            known.refs,
        )
    return Check(
        criterion,
        "unknown",
        field_name,
        source,
        f"{known.months} months documented. Confirm whether the total reaches {minimum}.",
        known.refs,
    )


_UNRESTRICTED = {
    "不限",
    "经验不限",
    "工作经验不限",
    "无经验要求",
    "无要求",
    "学历不限",
    "不限学历",
    "不限工作经验",
    "经验不限/应届生",
}

_WORK_MINIMUM = re.compile(
    r"(?:至少|不少于|满|有|具备)?([1-9]\d?)\+?年(?:及?以上|\+)?"
    r"(工作|相关工作|相关|开发|后端开发|服务端开发)经验"
)


def requirement_experience(job: Job, clause: str, cv: Profile) -> Check | None:
    """A stated period of employment cannot prove equally long specialist work."""
    match = _WORK_MINIMUM.fullmatch(normalize(clause).replace(" ", ""))
    if not match:
        return None
    if normalize(job.workYears or "") in _UNRESTRICTED:
        return Check(
            "experience_consistency",
            "unknown",
            "requirements",
            clause,
            "The summary has no minimum, but the qualifications specify one. Confirm which applies.",
        )
    minimum = int(match[1]) * 12
    overall = duration(cv.work)
    if match[2] == "工作" or (
        overall.complete and overall.months is not None and overall.months < minimum
    ):
        return years_minimum("experience", "requirements", clause, minimum, overall)
    scope = match[2]
    return years_minimum(scope, "requirements", clause, minimum, duration(cv.for_term(scope)))


def experience(job: Job, cv: Profile) -> Check | None:
    raw = job.workYears
    if raw is None or normalize(raw) in _UNRESTRICTED:
        return None
    text = normalize(raw).replace(" ", "")
    match = re.fullmatch(
        r"(?:经验|工作经验)?(?:至少|不少于|满)?(\d{1,2})(?:[-~至—](\d{1,2}))?\+?年(?:及?以上|\+|工作经验|经验)?",
        text,
    )
    known = duration(cv.work)
    if match:
        minimum = int(match[1]) * 12
        if match[2] and (
            int(match[2]) < int(match[1])
            or (known.months is not None and known.months > int(match[2]) * 12)
        ):
            return Check(
                "experience",
                "unknown",
                "workYears",
                raw,
                "Confirm whether the upper end of this experience range is strict.",
                known.refs,
            )
        if minimum == 0 and not match[2]:
            return None
        return years_minimum("experience", "workYears", raw, minimum, known)
    return Check(
        "experience", "unknown", "workYears", raw, "Review the original experience requirement."
    )


_DEGREE = re.compile(r"(高中|中专|大专|专科|本科|硕士|博士)(?:及?以上|或以上)?(?:学历)?")


def _degree(raw: str) -> str | None:
    match = _DEGREE.fullmatch(normalize(raw).replace(" ", ""))
    return match[1].replace("专科", "大专") if match else None


def education(job: Job, cv: Profile) -> Check | None:
    raw = job.education
    if raw is None or normalize(raw) in _UNRESTRICTED:
        return None
    return _education_check(raw, cv, "education")


def requirement_education(job: Job, clause: str, cv: Profile) -> Check | None:
    """Only compare a standalone degree. A major or study mode remains a separate condition."""
    minimum = _degree(clause)
    if not minimum:
        return None
    summary = _degree(job.education or "")
    if (summary and summary != minimum) or normalize(job.education or "") in _UNRESTRICTED:
        return Check(
            "education_consistency",
            "unknown",
            "requirements",
            clause,
            "The summary and qualifications state different education requirements.",
        )
    return _education_check(clause, cv, "requirements")


def _education_check(raw: str, cv: Profile, source: str) -> Check:
    levels = {"高中": 1, "中专": 1, "大专": 2, "本科": 3, "硕士": 4, "博士": 5}
    minimum = _degree(raw)
    if not minimum or not cv.education:
        return Check(
            "education",
            "unknown",
            source,
            raw,
            "Confirm the qualification and any additional requirements.",
        )
    got = cv.education
    if {got.degree, minimum} == {"中专", "高中"}:
        return Check(
            "education",
            "unknown",
            source,
            raw,
            "Verify whether the qualification is accepted.",
            [got.ref],
        )
    if levels[got.degree] >= levels[minimum]:
        return Check(
            "education",
            "supported",
            source,
            raw,
            "The cited qualification meets the stated minimum.",
            [got.ref],
        )
    if got.confirmed_highest:
        return Check(
            "education",
            "conflict",
            source,
            raw,
            "The confirmed highest qualification is below the minimum.",
            [got.ref],
        )
    return Check(
        "education",
        "unknown",
        source,
        raw,
        "Confirm the highest completed qualification.",
        [got.ref],
    )


_PAY = re.compile(
    r"(?:人民币|cny|¥)?(\d+(?:\.\d+)?)([k千万]?)(?:[-~至—](\d+(?:\.\d+)?)([k千万]?))?元?(?:(/月|每月|/年|每年))?(?:[·*×](\d{1,2})薪)?"
)
_UNIT = {"": 1, "k": 1000, "千": 1000, "万": 10000}


def salary(job: Job, floor: SalaryFloor) -> Check:
    raw = job.salary
    value = normalize(raw or "").replace(" ", "")
    unknown = Check(
        "salary",
        "unknown",
        "salary",
        raw,
        "Confirm pay amount, currency and period before comparing.",
    )
    if (match := _PAY.fullmatch(value)) is None:
        return unknown
    low, unit1, high, unit2, period, payments = match.groups()
    if (not period and not payments) or (
        payments and (period in {"/年", "每年"} or not 1 <= int(payments) <= 24)
    ):
        return unknown
    unit = "year" if period in {"/年", "每年"} else "month"
    if unit != floor.period:
        return unknown
    bottom = Decimal(low) * _UNIT[unit1 or unit2 or ""]
    top = Decimal(high or low) * _UNIT[unit2 or unit1 or ""]
    if bottom > top:
        return unknown
    if top < floor.cny:
        return Check("salary", "conflict", "salary", raw, "The entire range is below the minimum.")
    if bottom < floor.cny:
        return Check(
            "salary", "unknown", "salary", raw, "The range straddles the requested minimum."
        )
    return Check("salary", "supported", "salary", raw, "The lower end meets the requested minimum.")
