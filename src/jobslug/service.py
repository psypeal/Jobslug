"""One read-only account per process. No shared cache or persisted CV."""

import asyncio
import time
from collections import deque
from contextvars import Context
from importlib.resources import files
from typing import Any, Self

from pydantic import Field, SecretStr, model_validator

from .contracts import TTL, JobslugError, Model, SearchQuery, read_json
from .liepin import PageData, session
from .profile import Options
from .ranking import rank_jobs
from .search import Snapshot, collect


class RankRequest(Options):
    run_id: str = Field(
        pattern=r"^[0-9a-f]{32}$",
        description="Run ID returned by search_jobs in this process within the last 15 minutes.",
    )


class Pipeline(Model):
    query: SearchQuery
    options: Options = Field(default_factory=Options)

    @model_validator(mode="after")
    def require_prior_search(self) -> Self:
        if self.options.details:
            raise ValueError("use rank with a prior snapshot to supply observations")
        return self


class LocalRank(Model):
    snapshot: Snapshot
    options: Options = Field(default_factory=Options)


def example() -> dict[str, Any]:
    raw = read_json(files("jobslug").joinpath("data/demo.json").read_bytes())
    assert isinstance(raw, dict)
    return raw


async def demo_page(q: SearchQuery, n: int) -> PageData:
    sample = example()
    if q.jobName != sample["query"]["jobName"] or q.address != sample["query"]["address"]:
        raise JobslugError("demo_requires_shanghai_backend")
    pages = sample["pages"]
    return PageData(pages[n] if n < len(pages) else [], "0")


class Jobslug:
    def __init__(self, token: str | None = None, *, demo: bool = False):
        self._demo = demo
        self._token = SecretStr(token) if token and not demo else None
        self._runs: dict[str, Snapshot] = {}
        self._expiry: dict[str, asyncio.TimerHandle] = {}
        self._calls: deque[float] = deque()
        self._lock = asyncio.Lock()

    def _forget(self, key: str) -> None:
        self._runs.pop(key, None)
        if handle := self._expiry.pop(key, None):
            handle.cancel()

    def _prune(self) -> None:
        now = time.time()
        for key, run in list(self._runs.items()):
            if not 0 <= now - run.created_at < TTL:
                self._forget(key)

    def _remember(self, snap: Snapshot) -> None:
        self._prune()
        if len(self._runs) >= 8:
            self._forget(next(iter(self._runs)))
        self._runs[snap.run_id] = snap.model_copy(deep=True)
        # Evict listings even when the stdio server goes idle. Never capture
        # the host SDK's request context in a long-lived callback.
        delay = max(0, snap.created_at + TTL - time.time())
        self._expiry[snap.run_id] = asyncio.get_running_loop().call_later(
            delay, self._forget, snap.run_id, context=Context()
        )

    async def search_jobs(self, query: SearchQuery) -> Snapshot:
        if self._demo:
            snap = await collect(query, demo_page, source="demo")
        elif self._token is None:
            raise JobslugError("needs_auth")
        else:
            async with self._lock:
                async with session(self._token.get_secret_value()) as remote:

                    async def limited_page(q: SearchQuery, n: int) -> PageData:
                        now = time.monotonic()
                        while self._calls and self._calls[0] <= now - 60:
                            self._calls.popleft()
                        if len(self._calls) >= 60:
                            raise JobslugError("rate_limited")
                        self._calls.append(now)
                        return await remote.page(q, n)

                    snap = await collect(query, limited_page)
        self._remember(snap)
        return snap

    def rank_jobs(self, request: RankRequest) -> dict[str, Any]:
        self._prune()
        snap = self._runs.get(request.run_id)
        if snap is None:
            raise JobslugError("expired_or_unknown_run")
        return rank_jobs(snap, request)

    async def find(self, pipeline: Pipeline) -> dict[str, Any]:
        snap = await self.search_jobs(pipeline.query)
        return rank_jobs(snap, pipeline.options)
