"""Minimal, user-selected professional evidence. The agent keeps the raw CV."""

import re
from collections.abc import Iterable
from dataclasses import dataclass
from typing import Annotated, Literal, Self

from pydantic import Field, model_validator

from .contracts import JobId, Model, Term, normalize
from .details import Detail

Month = Annotated[str, Field(pattern=r"^(19|20)\d{2}-(0[1-9]|1[0-2])$")]
Degree = Literal["高中", "中专", "大专", "本科", "硕士", "博士"]


def index(month: str) -> int:
    year, part = month.split("-")
    return int(year) * 12 + int(part)


class Period(Model):
    ref: Term = Field(
        description="Short source reference such as P2 or Work 1. Omit personal data."
    )
    start: Month | None = Field(default=None, description="First credited month, inclusive.")
    end: Month | None = Field(default=None, description="First month after this period, exclusive.")
    months: int | None = Field(
        default=None,
        ge=0,
        le=1200,
        description="Explicit duration. Never infer skill time from employment.",
    )
    confirmed_total: bool = Field(
        default=False, description="Only true for an explicit career total, never a single example."
    )

    @model_validator(mode="after")
    def validate_period(self) -> Self:
        if self.start is not None and self.end is not None:
            if (
                index(self.start) >= index(self.end)
                or self.months is not None
                or self.confirmed_total
            ):
                raise ValueError("use increasing dates or a single explicit duration")
        elif (
            self.start is not None
            or self.end is not None
            or (self.confirmed_total and self.months is None)
        ):
            raise ValueError("incomplete duration")
        return self


class Skill(Period):
    name: Term = Field(description="One evidenced skill, professional specialty or role label.")


class Education(Model):
    degree: Degree
    ref: Term
    confirmed_highest: bool = False


@dataclass(frozen=True)
class Duration:
    months: int | None
    complete: bool
    refs: list[str]


def duration(facts: Iterable[Period]) -> Duration:
    """Union overlapping periods. Undated durations are lower bounds, never additive."""
    spans: list[tuple[int, int]] = []
    refs: set[str] = set()
    totals: set[int] = set()
    counts: list[int] = []
    for f in facts:
        if f.start and f.end:
            spans.append((index(f.start), index(f.end)))
        elif f.months is not None:
            counts.append(f.months)
            if f.confirmed_total:
                totals.add(f.months)
        else:
            continue
        refs.add(f.ref)
    if spans:
        elapsed = last = 0
        for a, b in sorted(spans):
            elapsed += max(0, b - max(last, a))
            last = max(last, b)
        counts.append(elapsed)
    months = max(counts, default=None)
    if len(totals) > 1 or (totals and months not in totals):
        raise ValueError("conflicting duration evidence")
    return Duration(months, bool(totals), sorted(refs))


class Profile(Model):
    version: Term = Field(
        description="Opaque user-selected CV version reference. Leave the document with the agent."
    )
    skills: list[Skill] = Field(default_factory=list, max_length=200)
    work: list[Period] = Field(
        default_factory=list, max_length=80, description="Overall employment evidence only."
    )
    education: Education | None = None

    @model_validator(mode="after")
    def validate_totals(self) -> Self:
        duration(self.work)
        for name in {normalize(f.name) for f in self.skills}:
            duration(self.for_term(name))
        return self

    def for_term(self, name: str) -> list[Skill]:
        return [f for f in self.skills if normalize(f.name) == normalize(name)]

    def evidenced(self, name: str) -> list[Skill]:
        """For presence checks only. A zero duration cannot establish a skill."""
        facts = self.for_term(name)
        if any(f.confirmed_total and f.months == 0 for f in facts):
            return []
        return [f for f in facts if f.months != 0]


class Anchor(Model):
    field: Literal[
        "jobName",
        "industry",
        "requirements",
        "description",
        "workYears",
        "education",
        "location",
        "salary",
    ]
    quote: Term = Field(description="Verbatim substring in that job field.")
    reason: Term = Field(description="Brief justification. Do not quote the CV.")


class RoleNote(Anchor):
    fit: Literal["direct", "adjacent", "unrelated", "uncertain"]


class Requirement(Anchor):
    skill: Term = Field(
        description="Skill explicitly present in the quote and required by the posting."
    )
    min_years: int | None = Field(
        default=None, ge=1, le=75, description="Only a lower bound explicit in this quote."
    )


class Assessment(Model):
    jobId: JobId
    role: RoleNote | None = None
    required: list[Requirement] = Field(default_factory=list, max_length=20)
    unresolved: list[Anchor] = Field(
        default_factory=list,
        max_length=20,
        description="Other mandatory conditions that need review.",
    )


class SalaryFloor(Model):
    cny: int = Field(ge=1, le=1_000_000_000)
    period: Literal["month", "year"]


class Options(Model):
    cv: Profile | None = Field(
        default=None, description="Omit to return role discovery without a personalized judgment."
    )
    must_have: list[Term] = Field(
        default_factory=list, max_length=20, description="Required skills to confirm on both sides."
    )
    preferences: list[Term] = Field(
        default_factory=list, max_length=20, description="Preferred skills, most important first."
    )
    ordered: bool = True
    min_salary: SalaryFloor | None = None
    require_explicit_city: bool = Field(
        default=False,
        description="Require the city itself in the listing. By default a uniquely mapped district also qualifies.",
    )
    allow_adjacent: bool = False
    require_details: bool = Field(
        default=False,
        description="Defer summary-only results. Supplying any details enables this for the whole run.",
    )
    details: list[Detail] = Field(
        default_factory=list,
        max_length=50,
        description="Optional, user-authorized observations of individual original postings. Local to this ranking call.",
    )
    assessments: list[Assessment] = Field(default_factory=list, max_length=500)
    limit: int = Field(
        default=5, ge=1, le=50, description="Maximum number of distinct groups in the shortlist."
    )

    @property
    def detail_mode(self) -> bool:
        return self.require_details or bool(self.details)

    @model_validator(mode="after")
    def validate_uniqueness(self) -> Self:
        names = [normalize(x) for x in self.preferences + self.must_have]
        if len(names) != len(set(names)):
            raise ValueError("each criterion must appear once")
        if len({a.jobId for a in self.assessments}) != len(self.assessments):
            raise ValueError("one assessment per job")
        if len({d.jobId for d in self.details}) != len(self.details):
            raise ValueError("one observation per job")
        return self


def contains(text: str, term: str) -> bool:
    """Conservative term match. Do not infer Java from JavaScript, or Go from Google."""
    value = normalize(term)
    prefix = r"(?<![a-z0-9_])" if re.match(r"[a-z0-9]", value) else ""
    suffix = r"(?![a-z0-9_+#])" if re.search(r"[a-z0-9+#]$", value) else ""
    return bool(re.search(prefix + re.escape(value) + suffix, normalize(text)))
