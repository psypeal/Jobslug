"""Small, POST-only client for Liepin's 2025-06-18 Streamable HTTP endpoint.

There is no generic tool dispatcher, endpoint override, redirect, cookie login,
remote prompt handler, or retry. Credentials never come from tool arguments.
"""

import asyncio
import json
import re
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass
from typing import Any

import httpx

from . import __version__
from .contracts import MAX_ROWS, JobslugError, SearchQuery, read_json

ENDPOINT = "https://open-agent.liepin.com/mcp/user"
PROTOCOL = "2025-06-18"
SEARCH = "user-search-job"
MAX_BYTES = 2_000_000
# Discovery can take longer than a search page. Give a slow connection
# time to complete within a per-RPC deadline without replaying any calls.
RPC_DEADLINE = 45
REQUIRED_FIELDS = {"jobName": "string", "address": "string", "page": "number"}
# The earlier pilot did not retain the numeric success code. Fail closed on
# any other value and report only a short numeric code for contract review.
ACCEPTED_CODES = {"0", "200"}


@dataclass(frozen=True)
class PageData:
    rows: list[Any]
    code: str


def _failure(message: str, default: str) -> str:
    if re.search(
        r"(?i)\b(?:401|403)\b|unauthori[sz]ed|forbidden|未登录|登录失效|授权失效|token.{0,15}(?:过期|失效|invalid|expired)",
        message,
    ):
        return "needs_auth"
    if re.search(r"(?i)\b429\b|rate limit|too many requests|限流|调用频繁|配额", message):
        return "rate_limited"
    return default


def _decode_result(result: dict[str, Any]) -> PageData:
    blocks = result.get("content")
    text = ""
    if (
        isinstance(blocks, list)
        and blocks
        and isinstance(blocks[0], dict)
        and blocks[0].get("type") == "text"
    ):
        text = blocks[0].get("text", "")
    if not isinstance(text, str):
        raise JobslugError("invalid_response")
    if result.get("isError", False) is not False:
        raise JobslugError(_failure(text[:512], "tool_error"))
    body = result.get("structuredContent")
    if body is None or text.lstrip().startswith("{"):
        try:
            decoded = read_json(text)
        except (ValueError, RecursionError):
            raise JobslugError(_failure(text[:512], "invalid_response")) from None
        if body is not None and decoded != body:
            raise JobslugError("inconsistent_response")
        body = decoded
    elif failure := _failure(text[:128], ""):
        raise JobslugError(failure)
    if not isinstance(body, dict):
        raise JobslugError("invalid_response")
    value = body.get("code")
    code = (
        str(value)
        if type(value) in (str, int) and re.fullmatch(r"-?[0-9]{1,6}", str(value))
        else None
    )
    message = " ".join(str(body.get(k, ""))[:256] for k in ("message", "msg", "error"))
    failure = _failure(f"{code} {message}", "")
    if failure:
        raise JobslugError(failure)
    if code not in ACCEPTED_CODES or body.get("success", True) is not True or body.get("error"):
        raise JobslugError("provider_error", code)
    data = body.get("data")
    rows = data.get("list") if isinstance(data, dict) else None
    if not isinstance(rows, list) or len(rows) > MAX_ROWS or code is None:
        raise JobslugError("invalid_response")
    return PageData(rows, code)


def _rpc_message(raw: bytes) -> dict[str, Any]:
    obj = read_json(raw)
    if not isinstance(obj, dict) or obj.get("jsonrpc") != "2.0":
        raise JobslugError("invalid_response")
    return obj


async def _receive(response: httpx.Response) -> dict[str, Any]:
    kind = response.headers.get("content-type", "").split(";")[0].strip().lower()
    if kind not in ("application/json", "text/event-stream"):
        raise JobslugError("invalid_response")
    buf = bytearray()
    total = 0
    async for chunk in response.aiter_bytes():
        total += len(chunk)
        if total > MAX_BYTES:
            raise JobslugError("response_too_large")
        buf.extend(chunk)
        if kind == "text/event-stream":
            while end := re.search(rb"\r?\n\r?\n", buf):
                frame = bytes(buf[: end.start()])
                del buf[: end.end()]
                lines = [
                    line[5:].lstrip(b" ")
                    for line in frame.splitlines()
                    if line.startswith(b"data:")
                ]
                if not lines:
                    continue
                obj = _rpc_message(b"\n".join(lines))
                if "id" in obj:
                    return obj
                if not str(obj.get("method", "")).startswith("notifications/"):
                    raise JobslugError("invalid_response")
    if kind == "application/json":
        return _rpc_message(bytes(buf))
    raise JobslugError("invalid_response")


class _Session:
    def __init__(self, client: httpx.AsyncClient, token: str | None):
        self.client = client
        self._token = token
        self._id = 0
        self._headers = {
            "Accept": "application/json, text/event-stream",
            "Accept-Encoding": "identity",
        }
        if token is not None:
            if not re.fullmatch(r"[!-~]{1,4096}", token):
                raise JobslugError("needs_auth")
            self._headers["x-user-token"] = token

    async def _post(self, method: str, params: dict[str, Any]) -> dict[str, Any]:
        payload: dict[str, Any] = {"jsonrpc": "2.0", "method": method, "params": params}
        if method != "notifications/initialized":
            self._id += 1
            payload["id"] = self._id
        try:
            async with asyncio.timeout(RPC_DEADLINE):
                self.client.cookies.clear()
                async with self.client.stream(
                    "POST", ENDPOINT, headers=self._headers, json=payload, follow_redirects=False
                ) as r:
                    if r.status_code in (401, 403):
                        raise JobslugError("needs_auth")
                    if r.status_code == 429:
                        raise JobslugError("rate_limited")
                    if r.is_redirect:
                        raise JobslugError("redirect_refused")
                    if method == "notifications/initialized" and r.status_code == 202:
                        return {}
                    if r.status_code != 200 or "id" not in payload:
                        raise JobslugError("http_error")
                    if method == "initialize" and "mcp-session-id" in r.headers:
                        session_id = r.headers["mcp-session-id"]
                        if not re.fullmatch(r"[!-~]{1,512}", session_id):
                            raise JobslugError("invalid_response")
                        self._headers["MCP-Session-Id"] = session_id
                    msg = await _receive(r)
        except (TimeoutError, httpx.TimeoutException):
            raise JobslugError("timeout") from None
        except (httpx.HTTPError, OSError):
            raise JobslugError("transport_error") from None
        except (ValueError, RecursionError):
            raise JobslugError("invalid_response") from None
        if "error" in msg:
            raise JobslugError(_failure(str(msg["error"])[:512], "rpc_error"))
        if type(msg.get("id")) is not int or msg["id"] != self._id or "method" in msg:
            raise JobslugError("invalid_response")
        result = msg.get("result")
        if not isinstance(result, dict):
            raise JobslugError("invalid_response")
        if self._token and self._token in json.dumps(result, ensure_ascii=False):
            raise JobslugError("unsafe_response")
        return result

    async def discover(self) -> None:
        init = await self._post(
            "initialize",
            {
                "protocolVersion": PROTOCOL,
                "capabilities": {},
                "clientInfo": {"name": "jobslug", "version": __version__},
            },
        )
        caps = init.get("capabilities")
        if (
            init.get("protocolVersion") != PROTOCOL
            or not isinstance(caps, dict)
            or not isinstance(caps.get("tools"), dict)
        ):
            raise JobslugError("incompatible_server")
        self._headers["MCP-Protocol-Version"] = PROTOCOL
        await self._post("notifications/initialized", {})
        tools = (await self._post("tools/list", {})).get("tools")
        if not isinstance(tools, list):
            raise JobslugError("incompatible_schema")
        matches = [t for t in tools if isinstance(t, dict) and t.get("name") == SEARCH]
        if len(matches) != 1 or not isinstance(schema := matches[0].get("inputSchema"), dict):
            raise JobslugError("incompatible_schema")
        props = schema.get("properties")
        req = schema.get("required", [])
        if (
            schema.get("type") != "object"
            or not isinstance(props, dict)
            or not isinstance(req, list)
            or any(k not in REQUIRED_FIELDS for k in req if isinstance(k, str))
            or not all(isinstance(k, str) for k in req)
            or not all(
                isinstance(props.get(k), dict) and props[k].get("type") == v
                for k, v in REQUIRED_FIELDS.items()
            )
        ):
            raise JobslugError("incompatible_schema")

    async def page(self, query: SearchQuery, index: int) -> PageData:
        if not self._token:
            raise JobslugError("needs_auth")
        if type(index) is not int or not 0 <= index < query.max_pages:
            raise JobslugError("invalid_request")
        result = await self._post(
            "tools/call",
            {
                "name": SEARCH,
                "arguments": {"jobName": query.jobName, "address": query.address, "page": index},
            },
        )
        page = _decode_result(result)
        # Check the nested JSON after decoding too. An escaped token inside
        # a text block must not become visible in search results.
        if self._token in json.dumps(page.rows, ensure_ascii=False):
            raise JobslugError("unsafe_response")
        return page


@asynccontextmanager
async def session(
    token: str | None = None, *, transport: httpx.AsyncBaseTransport | None = None
) -> AsyncIterator[_Session]:
    async with httpx.AsyncClient(
        transport=transport,
        trust_env=False,
        timeout=httpx.Timeout(30, connect=15),
        follow_redirects=False,
    ) as client:
        remote = _Session(client, token)
        await remote.discover()
        yield remote


async def check_schema() -> dict[str, Any]:
    """Public compatibility check. Never reads a token or invokes a tool."""
    async with session():
        return {
            "status": "compatible",
            "endpoint": ENDPOINT,
            "protocol": PROTOCOL,
            "tool": SEARCH,
            "fields": REQUIRED_FIELDS,
        }
