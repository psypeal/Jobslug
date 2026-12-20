"""Bind a host's read-only page observations to one ranking call.

No browser, URL resolution, HTTP client or persistence. A host can attest to
what it saw, but this process cannot independently authenticate page contents.
"""

import re
from typing import Literal, Self

from pydantic import Field, model_validator

from .contracts import Job, JobId, JobslugError, Model, normalize, valid_link

_INCOMPLETE = re.compile(
    r"展开全部|展开更多|查看完整|登录后(?:可)?查看|安全验证|访问异常|"
    r"\.{3,}\s*$|…\s*$|\[truncated\]\s*$",
    re.I | re.M,
)
_CONTROL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f\ud800-\udfff]")


class Detail(Model):
    jobId: JobId
    jobDetailUrl: str = Field(max_length=2000, description="Exact original URL on this ID.")
    status: Literal["complete", "transient", "partial", "unavailable"] = Field(
        description=(
            "Complete and transient require both visible sections and the next heading. "
            "Use transient if the page then vanished. For partial/unavailable send ID and URL only."
        )
    )
    jobName: str | None = Field(default=None, max_length=300)
    company: str | None = Field(default=None, max_length=300)
    location: str | None = Field(default=None, max_length=300)
    description: str | None = Field(
        default=None, max_length=4000, description="Verbatim duties. Omit page chrome and contacts."
    )
    requirements: str | None = Field(
        default=None, max_length=2000, description="Verbatim qualifications, including preferences."
    )
    next_heading: Literal["其他信息", "工作地点", "职位地址", "公司简介", "猎聘温馨提示"] | None = (
        None
    )

    @model_validator(mode="after")
    def validate_observation(self) -> Self:
        if not valid_link(self.jobDetailUrl):
            raise ValueError("invalid original URL")
        required = (
            self.jobName,
            self.company,
            self.description,
            self.requirements,
            self.next_heading,
        )
        if self.status in ("unavailable", "partial"):
            if any(value is not None for value in (*required, self.location)):
                raise ValueError("incomplete observations cannot supply evidence")
        elif not all(value and value.strip() for value in required):
            raise ValueError("missing detail evidence")
        elif any(
            value is not None
            and (not value.strip() or _CONTROL.search(value) or _INCOMPLETE.search(value))
            for value in (*required, self.location)
        ):
            raise ValueError("incomplete or invalid text")
        return self

    def bind(self, job: Job) -> Job:
        """Use a new view for this ID only. Never replace provider statements."""
        if job.jobId != self.jobId or job.jobDetailUrl != self.jobDetailUrl:
            raise JobslugError("detail_mismatch")
        if self.status in ("partial", "unavailable"):
            return job
        if normalize(job.jobName) != normalize(self.jobName or "") or normalize(
            job.company
        ) != normalize(self.company or ""):
            raise JobslugError("detail_mismatch")
        if job.differences or any(
            original and original.strip() and original != reported
            for original, reported in (
                (job.description, self.description),
                (job.requirements, self.requirements),
            )
        ):
            raise JobslugError("conflicting_evidence")
        return job.model_copy(
            update={"description": self.description, "requirements": self.requirements}
        )


def has_both_sections(job: Job) -> bool:
    return all(
        text and text.strip() and not _INCOMPLETE.search(text)
        for text in (job.description, job.requirements)
    )
