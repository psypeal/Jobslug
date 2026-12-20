"""Bounded search. A page budget is independent of the requested shortlist size."""

import re
import time
from collections import Counter
from collections.abc import Awaitable, Callable
from typing import Literal, Self
from uuid import uuid4

from pydantic import Field, model_validator

from .contracts import (
    MAX_PAGES,
    MAX_ROWS,
    Difference,
    Job,
    JobId,
    JobslugError,
    Listing,
    Model,
    Position,
    SearchQuery,
    normalize,
)
from .liepin import PageData

PageReader = Callable[[SearchQuery, int], Awaitable[PageData]]
StopReason = Literal["budget_reached", "empty_page", "no_new_ids", "page_failed", "invalid_page"]


def group_key(job: Listing) -> tuple[str, ...]:
    company = normalize(job.company)
    if re.search(
        r"(^某|^匿名|^保密|^未公开|^不公开|^未知|^猎头|^confidential|^undisclosed|^unknown|^n/a$|^[*＊\-—\s]+$|公司名称保密)",
        company,
    ):
        return ("unique", job.jobId)
    return ("named", company, normalize(job.jobName))


def groups(jobs: list[Job]) -> list[list[str]]:
    members: dict[tuple[str, ...], list[str]] = {}
    for job in jobs:
        members.setdefault(group_key(job), []).append(job.jobId)
    return list(members.values())


class PageReport(Model):
    page: int = Field(ge=0, lt=MAX_PAGES)
    rows: int | None = Field(default=None, ge=0, le=MAX_ROWS)
    invalid: int = Field(default=0, ge=0, le=MAX_ROWS)
    new_ids: int = Field(default=0, ge=0, le=MAX_ROWS)
    provider_code: str | None = Field(default=None, pattern=r"^-?\d{1,6}$")
    error: str | None = Field(default=None, pattern=r"^[a-z_]{1,48}$")


class Coverage(Model):
    pages: list[PageReport] = Field(min_length=1, max_length=MAX_PAGES)
    stop_reason: StopReason
    rows: int
    distinct_ids: int
    display_groups: int
    invalid_rows: int
    total_available: None = None
    confirmed_filters: None = None


class Snapshot(Model):
    source: Literal["liepin", "demo"]
    run_id: str = Field(pattern=r"^[0-9a-f]{32}$")
    created_at: int
    query: SearchQuery
    status: Literal["bounded", "empty", "partial"]
    coverage: Coverage
    groups: list[list[JobId]]
    jobs: list[Job] = Field(max_length=MAX_PAGES * MAX_ROWS)

    @model_validator(mode="after")
    def consistent(self) -> Self:
        counts = self.coverage
        if (
            len(self.jobs) != counts.distinct_ids
            or len({j.jobId for j in self.jobs}) != len(self.jobs)
            or groups(self.jobs) != self.groups
            or len(self.groups) != counts.display_groups
            or (not self.jobs) != (self.status == "empty")
        ):
            raise ValueError("inconsistent job groups")
        pages = counts.pages
        if len(pages) > self.query.max_pages or [p.page for p in pages] != list(range(len(pages))):
            raise ValueError("inconsistent page numbers")
        positions = {(s.page, s.ordinal) for j in self.jobs for s in j.sources}
        per_page = Counter(p for p, _ in positions)
        new_per_page = Counter(j.sources[0].page for j in self.jobs)
        last = pages[-1]
        if last.rows is None:
            expected: StopReason = "page_failed"
        elif last.rows == 0:
            expected = "empty_page"
        elif last.invalid == last.rows:
            expected = "invalid_page"
        elif last.new_ids == 0:
            expected = "no_new_ids"
        else:
            expected = "budget_reached"
        partial = bool(counts.invalid_rows) or expected in {
            "page_failed",
            "invalid_page",
            "no_new_ids",
        }
        if (
            expected != counts.stop_reason
            or (self.status == "partial") != partial
            or (expected == "budget_reached" and len(pages) != self.query.max_pages)
            or any(p.error or not p.new_ids for p in pages[:-1])
            or bool(last.error) != (expected in {"page_failed", "invalid_page"})
            or any(
                (p.rows or 0) != p.invalid + per_page[p.page] or p.new_ids != new_per_page[p.page]
                for p in pages
            )
        ):
            raise ValueError("inconsistent page coverage")
        if (
            len(positions) != sum(len(j.sources) for j in self.jobs)
            or counts.rows != sum((p.rows or 0) for p in pages)
            or counts.invalid_rows != sum(p.invalid for p in pages)
            or counts.rows != len(positions) + counts.invalid_rows
            or any(p >= len(pages) or i > (pages[p].rows or 0) for p, i in positions)
            or sum(p.new_ids for p in pages) != counts.distinct_ids
        ):
            raise ValueError("inconsistent source positions")
        return self


def _add(jobs: dict[str, Job], listing: Listing, source: Position) -> None:
    first = jobs.get(listing.jobId)
    if first is None:
        jobs[listing.jobId] = Job(**listing.model_dump(), sources=[source])
        return
    first.sources.append(source)
    changes = {
        name: value for name, value in listing.model_dump().items() if value != getattr(first, name)
    }
    if changes:
        # Never splice fields from different observations into one "better" job.
        first.differences.append(Difference(source=source, changes=changes))


async def collect(
    query: SearchQuery, read: PageReader, *, source: Literal["liepin", "demo"] = "liepin"
) -> Snapshot:
    jobs: dict[str, Job] = {}
    pages: list[PageReport] = []
    stop: StopReason = "budget_reached"
    created = int(time.time())
    for number in range(query.max_pages):
        try:
            result = await read(query, number)
        except JobslugError as e:
            if not jobs:
                raise
            pages.append(PageReport(page=number, error=e.code, provider_code=e.provider_code))
            stop = "page_failed"
            break
        report = PageReport(page=number, rows=len(result.rows), provider_code=result.code)
        pages.append(report)
        if not result.rows:
            stop = "empty_page"
            break
        before = len(jobs)
        for ordinal, row in enumerate(result.rows, 1):
            try:
                listing = Listing.from_provider(row)
            except ValueError:
                report.invalid += 1
                continue
            _add(jobs, listing, Position(page=number, ordinal=ordinal))
        report.new_ids = len(jobs) - before
        if report.invalid == len(result.rows):
            if not jobs:
                raise JobslugError("invalid_page")
            report.error = "invalid_page"
            stop = "invalid_page"
            break
        if report.new_ids == 0:
            stop = "no_new_ids"
            break
    results = list(jobs.values())
    families = groups(results)
    invalid = sum(p.invalid for p in pages)
    partial = bool(invalid) or stop in {"page_failed", "no_new_ids", "invalid_page"}
    return Snapshot(
        source=source,
        run_id=uuid4().hex,
        created_at=created,
        query=query,
        status="partial" if partial else "bounded" if results else "empty",
        coverage=Coverage(
            pages=pages,
            stop_reason=stop,
            rows=sum(p.rows or 0 for p in pages),
            distinct_ids=len(jobs),
            display_groups=len(families),
            invalid_rows=invalid,
        ),
        groups=families,
        jobs=results,
    )
