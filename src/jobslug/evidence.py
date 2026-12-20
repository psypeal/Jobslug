"""Tie each skill comparison to the same listing and current CV version."""

import re
import unicodedata
from collections.abc import Iterator
from dataclasses import dataclass
from typing import Literal

from .contracts import Job, JobslugError, normalize
from .criteria import Check, requirement_education, requirement_experience, years_minimum
from .profile import Assessment, Options, Profile, contains, duration
from .roles import backend_query

_FIELDS = ("jobName", "requirements", "description")
_SENTENCE = re.compile(r"[。；;\n!?！？]+")
_NEGATIVE = re.compile(
    r"(?:无需|无须|不需要|不使用|不用|不要求|不涉及|不支持|不做|不含|不招|不负责|弃用|排除|without\b|\bno\b|\bnot\b)",
    re.I,
)
_REQUIRED = re.compile(r"必须|必备|硬性要求|要求具备|任职要求|\brequired\b|\bmust\b", re.I)
_OPTIONAL = re.compile(r"加分|优先|最好|可选|preferred|nice to have|a plus", re.I)
_SKILL = r"[A-Za-z][A-Za-z0-9+#.-]*?(?: [A-Za-z][A-Za-z0-9+#.-]*?)??"
_PREFIX = r"(?:(?:必须|要求|需要)\s*)?(?:(?:具备|拥有|有)\s*)?"
_YEARS = r"(?<![\d.-])(?P<years>[1-9][0-9]?)\s*\+?\s*年(?:及?以上|\+)?"
_MIN = re.compile(
    rf"{_PREFIX}(?P<skill>{_SKILL})\s*(?:开发经验|经验|开发)?\s*(?:至少|不少于|满)?\s*{_YEARS}(?:开发经验|经验)?",
    re.I,
)
_MIN_FIRST = re.compile(
    rf"{_PREFIX}(?:至少|不少于|满)?\s*{_YEARS}\s*(?P<skill>{_SKILL})\s*(?:开发经验|实战经验|经验)?",
    re.I,
)
_MIN_ENGLISH = re.compile(
    rf"(?:must have |at least )?(?P<years>[1-9][0-9]?)\+?\s+years?\s+(?:of |with )?(?P<skill>{_SKILL})(?: experience)?(?: required)?",
    re.I,
)
_DURATION = re.compile(
    r"(?:[0-9零一二三四五六七八九十两]+)\s*\+?\s*(?:年|个?月|years?\b|months?\b)", re.I
)
_NAMED = re.compile(
    rf"(?:必须|必备|要求|需要|must have |required )?\s*(?:熟练掌握|掌握|熟悉|精通|会使用|具备|使用|有)?\s*(?P<skill>{_SKILL})(?:\s*(?:实战经验|经验|技术))?(?:必备| required)?",
    re.I,
)
_NUMBERED = re.compile(
    r"^\s*(?:(?:任职|职位|岗位)要求\s*[:：]?\s*)?(?:[（(]?\d{1,2}[、)）.．]\s*(?!\d))?"
)
_LIST = re.compile(
    rf"(?:必须|需要)?(?:熟练掌握|掌握|熟悉|精通|会使用|具备|使用)\s*"
    rf"(?P<items>{_SKILL}(?:\s*、\s*{_SKILL})+)",
    re.I,
)
_INDEPENDENT = re.compile(
    r"[，,]\s*(?=(?:必须|需要|熟悉|精通|熟练|掌握|具备|有|(?:并)?了解|"
    r"(?:至少|不少于)?[1-9]\d?\s*\+?\s*年(?:及?以上)?(?:后端开发|服务端开发|工作|开发|相关(?:工作)?)经验|"
    r"(?:本科|硕士|博士|大专)|(?:[A-Za-z][A-Za-z0-9+#. -]*)\s*优先))"
)


def _qualifications(text: str) -> Iterator[str]:
    """Keep mixed requirements distinct without turning alternatives into a checklist."""
    clause = _NUMBERED.sub("", text, count=1).strip()
    if not clause:
        return
    start = 0
    for boundary in _INDEPENDENT.finditer(clause):
        if re.search(
            r"或$|任选|其中|之一|至少一种|任一|\bor\b", clause[start : boundary.start()], re.I
        ):
            continue
        if piece := clause[start : boundary.start()].strip():
            yield piece
        start = boundary.end()
    if last := clause[start:].strip():
        yield last


def _statements(job: Job) -> Iterator[tuple[str, str]]:
    for field in _FIELDS:
        for clause in _SENTENCE.split(getattr(job, field) or ""):
            if clause.strip():
                if field == "requirements":
                    for item in _qualifications(clause):
                        yield field, item
                else:
                    yield field, clause.strip()


def _excerpt(text: str, name: str) -> str:
    # A plain substring can pick JavaScript instead of Java or miss full-width
    # text. Check a little surrounding context to avoid invented word breaks.
    if len(text) <= 180:
        return text
    for pos in range(0, len(text), 64):
        piece = text[pos : pos + 180]
        if contains(piece, name) and contains(text[max(0, pos - 1) : pos + 181], name):
            return piece
    return text


def verify_notes(job: Job, notes: Assessment) -> None:
    for anchor in [*notes.required, *notes.unresolved, *([notes.role] if notes.role else [])]:
        if anchor.quote not in (getattr(job, anchor.field) or ""):
            raise JobslugError("invalid_evidence")
    for req in notes.required:
        # A cropped mention can hide a negation, preference or upper bound.
        # A requirement must be supportable in an enclosing statement.
        context = [
            text for field, text in _statements(job) if req.field == field and req.quote in text
        ]
        if (
            not contains(req.quote, req.skill)
            or not context
            or any(
                not contains(s, req.skill)
                or _NEGATIVE.search(s)
                or (_OPTIONAL.search(s) and not _REQUIRED.search(s))
                for s in context
            )
        ):
            raise JobslugError("invalid_evidence")
        if req.min_years is not None and (
            not re.search(
                rf"(?<![\d.-]){req.min_years}\s*\+?\s*(?:年|years?\b)", normalize(req.quote)
            )
            or len(_DURATION.findall(normalize(req.quote))) != 1
            or any(
                re.search(r"以内|以下|最多|不超过|至多|up to|at most|maximum", normalize(s))
                for s in context
            )
        ):
            raise JobslugError("invalid_evidence")


def _skill(
    job: Job, term: str, cv: Profile | None, *, preference: bool = False, trust_title: bool = True
) -> Check:
    kind: Literal["preference", "hard"] = "preference" if preference else "hard"
    mentions = [
        (key, value)
        for key, value in _statements(job)
        if (trust_title or key != "jobName") and contains(value, term)
    ]
    if not mentions:
        return Check(
            term,
            "unknown",
            "jobName/requirements/description",
            None,
            "No explicit job-side evidence.",
            kind=kind,
        )
    positive = [p for p in mentions if not _NEGATIVE.search(p[1])]

    # A bare keyword or a collaboration clause must not hide a real duty later on.
    def priority(mention: tuple[str, str]) -> int:
        key, text = mention
        if _INCIDENTAL.search(text):
            return 3
        if key == "jobName":
            return 0
        if _OPTIONAL.search(text) or (key == "description" and _WORK.search(text)):
            return 1
        return 2

    key, sentence = min(positive or mentions, key=priority)
    quote = _excerpt(sentence, term)
    if len(positive) != len(mentions):
        if not positive and re.search(
            r"(?:不使用|不涉及|弃用|不支持|不做|不含|排除)\s*" + re.escape(normalize(term)),
            normalize(sentence),
        ):
            return Check(
                term,
                "conflict",
                key,
                quote,
                "This job explicitly rules out the requested skill.",
                kind=kind,
            )
        return Check(
            term, "unknown", key, quote, "Review the negated or conflicting mention.", kind=kind
        )
    if cv is None:
        return Check(
            term,
            "supported",
            key,
            quote,
            "The listing mentions this skill. CV not assessed.",
            kind=kind,
        )
    facts = cv.evidenced(term)
    if not facts:
        return Check(term, "unknown", key, quote, f"Which project, if any, used {term}?", kind=kind)
    return Check(
        term,
        "supported",
        key,
        quote,
        "The listing and cited CV evidence both mention this skill.",
        sorted({f.ref for f in facts}),
        kind=kind,
    )


def _requirement(name: str, key: str, quote: str, years: int | None, cv: Profile) -> Check:
    if years:
        return years_minimum(name, key, quote, years * 12, duration(cv.for_term(name)))
    facts = cv.evidenced(name)
    if not facts:
        return Check(name, "unknown", key, quote, f"Which project, if any, used {name}?")
    return Check(
        name,
        "supported",
        key,
        quote,
        "The CV documents the required skill.",
        sorted({f.ref for f in facts}),
    )


def _requirements(job: Job, notes: Assessment, cv: Profile) -> Iterator[Check]:
    for req in notes.required:
        yield _requirement(req.skill, req.field, req.quote, req.min_years, cv)
    for key, clause in _statements(job):
        if _OPTIONAL.search(clause) and not _REQUIRED.search(clause):
            continue
        anchored = [r for r in notes.required if r.field == key and r.quote == clause]
        if key == "requirements":
            if degree := requirement_education(job, clause, cv):
                yield degree
                continue
            if exp := requirement_experience(job, clause, cv):
                yield exp
                continue
            if stack := _LIST.fullmatch(clause):
                for item in stack["items"].split("、"):
                    name = item.strip()
                    if not any(normalize(r.skill) == normalize(name) for r in anchored):
                        yield _requirement(name, key, clause, None, cv)
                continue
        # Normalize only for parsing. Preserve the original on every check.
        parsed = " ".join(unicodedata.normalize("NFKC", clause).split())
        minimum = (
            _MIN.fullmatch(parsed) or _MIN_FIRST.fullmatch(parsed) or _MIN_ENGLISH.fullmatch(parsed)
        )
        mandatory = key == "requirements" or _REQUIRED.search(clause)
        if not mandatory and not minimum:
            continue
        named = minimum or _NAMED.fullmatch(parsed)
        if named and not _NEGATIVE.search(clause):
            skill = named["skill"]
            years = int(minimum["years"]) if minimum else None
            if not any(
                normalize(r.skill) == normalize(skill) and r.min_years == years for r in anchored
            ):
                yield _requirement(skill, key, clause, years, cv)
        # A quote that mentions one skill cannot resolve an unparsed duration
        # or a compound condition on the candidate's behalf.
        elif (
            not anchored
            or _DURATION.search(normalize(clause))
            or re.search(r"和|以及|并且|同时|、|[/&]|\band\b", clause, re.I)
        ):
            yield Check(
                "requirement",
                "unknown",
                key,
                clause[:180],
                "Review this mandatory condition with the agent.",
            )


def skills(job: Job, notes: Assessment, opts: Options, *, trust_title: bool = True) -> list[Check]:
    checks = [_skill(job, t, opts.cv, trust_title=trust_title) for t in opts.must_have]
    checks.extend(
        _skill(job, t, opts.cv, preference=True, trust_title=trust_title) for t in opts.preferences
    )
    for issue in notes.unresolved:
        checks.append(Check("unresolved", "unknown", issue.field, issue.quote, issue.reason))
    if not opts.cv:
        return checks
    checks.extend(_requirements(job, notes, opts.cv))
    already = {normalize(c.criterion) for c in checks}
    # Matched incidental terms provide evidence but never add preference points.
    for term in sorted({f.name for f in opts.cv.skills}, key=lambda s: (normalize(s), s)):
        if normalize(term) in already:
            continue
        check = _skill(job, term, opts.cv, trust_title=trust_title)
        if check.verdict == "supported":
            checks.append(
                Check(
                    term,
                    check.verdict,
                    check.field,
                    check.job_value,
                    check.reason,
                    check.cv_refs,
                    "supporting",
                )
            )
            already.add(normalize(term))
    return checks


# One band for the strongest *kind* of evidence. Extra terms, repeated words,
# additional CV projects and years in excess of a minimum never add weight.
Basis = Literal["title", "requirement", "preferred", "duty"]
_GENERIC = {
    "开发",
    "软件",
    "研发",
    "工程师",
    "程序员",
    "技术",
    "系统",
    "平台",
    "服务",
    "高级",
    "资深",
    "经验",
    "工作",
    "项目",
    "管理",
    "能力",
    "团队",
    "软件开发",
    "软件工程师",
    "开发工程师",
    "development",
    "developer",
    "engineer",
    "software",
    "senior",
    "software engineer",
}
_INCIDENTAL = re.compile(
    r"对接|联调|协作|配合|调用|培训|转岗|非\s*[a-z]|"
    r"\b(?:interface with|coordinate with|collaborate with|training)\b",
    re.I,
)
_WORK = re.compile(
    r"使用|采用|基于|搭建|维护|实现|构建|负责|开发|研发|设计|优化|"
    r"\b(?:build|design|implement|develop|maintain|using|use)\b",
    re.I,
)


@dataclass(frozen=True)
class Specialty:
    criterion: str
    basis: Basis
    field: str
    cv_refs: list[str]


@dataclass(frozen=True)
class Alignment:
    level: Literal["explicit", "contextual", "unconfirmed"]
    matches: list[Specialty]

    @property
    def priority(self) -> int:
        return {"explicit": 0, "contextual": 1, "unconfirmed": 2}[self.level]


def _basis(job: Job, check: Check) -> Basis | None:
    text = normalize(check.job_value or "")
    if _NEGATIVE.search(text) or _INCIDENTAL.search(text):
        return None
    if check.kind == "hard":
        # Requirements can come from an agent's cropped quote or the parser.
        # Don't boost a disputed term just because one clause was affirmative.
        if any(
            contains(stmt, check.criterion) and _NEGATIVE.search(normalize(stmt))
            for _, stmt in _statements(job)
        ):
            return None
        return "requirement"
    if _OPTIONAL.search(text):
        return "preferred"
    if check.field == "jobName":
        return "title"
    if check.field == "description" and _WORK.search(text):
        return "duty"
    return None


def alignment(job: Job, query: str, checks: list[Check], opts: Options) -> Alignment | None:
    """Use only supported comparisons from skills() for this posting and CV."""
    if opts.cv is None:
        return None
    used = {normalize(s) for s in opts.must_have + opts.preferences}
    skills_on_cv = {normalize(s.name) for s in opts.cv.skills}
    explicit: list[Specialty] = []
    contextual: list[Specialty] = []
    for check in checks:
        name = normalize(check.criterion)
        if (
            check.verdict != "supported"
            or not check.cv_refs
            or name not in skills_on_cv
            or name in {"experience", "education"}
            or name in used
            or name in _GENERIC
            or contains(query, name)
            or (backend_query(query) and backend_query(name))
        ):
            continue
        basis = _basis(job, check)
        if basis is not None:
            bucket = explicit if basis in ("title", "requirement") else contextual
            bucket.append(Specialty(check.criterion, basis, check.field, check.cv_refs))
            used.add(name)
    if explicit:
        return Alignment("explicit", explicit)
    if contextual:
        return Alignment("contextual", contextual)
    return Alignment("unconfirmed", [])
