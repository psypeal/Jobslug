"""Shared validation at the CLI, MCP, and provider boundaries."""

import json
import re
import unicodedata
from typing import Annotated, Any, Self
from urllib.parse import urlsplit

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StringConstraints,
    field_validator,
    model_validator,
)

Term = Annotated[
    str,
    StringConstraints(
        strip_whitespace=True, min_length=1, max_length=100, pattern=r"^[^\x00-\x1f\x7f]+$"
    ),
]
JobId = Annotated[
    str, StringConstraints(min_length=1, max_length=100, pattern=r"^[a-zA-Z0-9._:-]+$")
]
MAX_PAGES = 5
MAX_ROWS = 100
TTL = 900


def normalize(value: str) -> str:
    return " ".join(unicodedata.normalize("NFKC", value).casefold().split())


class Model(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, hide_input_in_errors=True)


class JobslugError(Exception):
    """Public failures carry a fixed code, never an upstream error message."""

    def __init__(self, code: str, provider_code: str | None = None):
        super().__init__(code)
        self.code = code
        self.provider_code = provider_code

    def public(self) -> dict[str, Any]:
        out: dict[str, Any] = {"status": "error", "error": self.code}
        if self.provider_code is not None:
            out["provider_code"] = self.provider_code
        return out


def read_json(raw: str | bytes) -> Any:
    def unique(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
        data: dict[str, Any] = {}
        for key, value in pairs:
            if key in data:
                raise ValueError("duplicate key")
            data[key] = value
        return data

    def invalid(value: str) -> None:
        raise ValueError("invalid number")

    return json.loads(raw, object_pairs_hook=unique, parse_constant=invalid)


class SearchQuery(Model):
    jobName: Term = Field(description="Role keyword for Liepin, e.g. 后端开发. No CV text.")
    address: Term = Field(description="Requested city, e.g. 上海.")
    max_pages: int = Field(
        default=2, ge=1, le=MAX_PAGES, description="Search budget, starting at page 0."
    )

    @field_validator("jobName", "address")
    @classmethod
    def only_terms(cls, term: str) -> str:
        if re.search(
            r"://|@|x-user-token|bearer\s|(?:\d[\s-]?){11}|liepin_(?:user|mcp)_token",
            normalize(term),
        ):
            raise ValueError("provide only role and city")
        return term


def valid_link(link: str) -> bool:
    try:
        url = urlsplit(link)
    except ValueError:
        return False
    return bool(
        url.scheme == "https"
        and url.netloc.lower() == "www.liepin.com"
        and re.fullmatch(r"/job/[A-Za-z0-9_-]+\.shtml", url.path)
        and "?" not in link
        and "#" not in link
        and not re.search(r'[\s\\<>"\x00-\x1f\x7f]', link)
    )


class Listing(Model):
    jobId: JobId
    jobName: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=300)]
    company: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=300)]
    location: str | None = Field(default=None, max_length=300)
    salary: str | None = Field(default=None, max_length=200)
    workYears: str | None = Field(default=None, max_length=200)
    education: str | None = Field(default=None, max_length=200)
    industry: str | None = Field(default=None, max_length=300)
    jobType: Annotated[str, StringConstraints(max_length=100)] | int | None = None
    jobDetailUrl: str | None = Field(default=None, max_length=2000)
    description: str | None = Field(default=None, max_length=4000)
    requirements: str | None = Field(default=None, max_length=2000)

    @field_validator("jobDetailUrl")
    @classmethod
    def check_link(cls, url: str | None) -> str | None:
        if url is not None and not valid_link(url):
            raise ValueError("untrusted listing URL")
        return url

    @field_validator("*")
    @classmethod
    def safe_text(cls, value: Any) -> Any:
        if isinstance(value, str) and re.search(
            r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f\ud800-\udfff]", value
        ):
            raise ValueError("invalid control character")
        return value

    @classmethod
    def from_provider(cls, row: Any) -> Self:
        if not isinstance(row, dict):
            raise ValueError("invalid row")
        data = {k: v for k, v in row.items() if k in cls.model_fields}
        if type(data.get("jobId")) is int:
            data["jobId"] = str(data["jobId"])
        if isinstance(data.get("industry"), list) and all(
            isinstance(v, str) for v in data["industry"]
        ):
            data["industry"] = " / ".join(data["industry"])
        return cls.model_validate(data)


class Position(Model):
    page: int = Field(ge=0, lt=MAX_PAGES)
    ordinal: int = Field(ge=1, le=MAX_ROWS)


class Difference(Model):
    source: Position
    changes: dict[str, str | int | None]


class Job(Listing):
    sources: list[Position] = Field(min_length=1, max_length=MAX_ROWS * MAX_PAGES)
    differences: list[Difference] = Field(default_factory=list, max_length=MAX_ROWS * MAX_PAGES)

    @model_validator(mode="after")
    def check_differences(self) -> Self:
        original = self.model_dump(include=set(Listing.model_fields))
        positions = [(s.page, s.ordinal) for s in self.sources]
        if positions != sorted(set(positions)):
            raise ValueError("invalid source positions")
        changed = set()
        for item in self.differences:
            key = (item.source.page, item.source.ordinal)
            if (
                item.source not in self.sources[1:]
                or "jobId" in item.changes
                or not item.changes
                or key in changed
            ):
                raise ValueError("invalid observation")
            changed.add(key)
            Listing.model_validate(original | item.changes)
        return self
