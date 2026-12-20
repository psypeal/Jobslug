"""Exercise the wire format, including HTTP-successful application errors."""

import asyncio
import json

import httpx
import pytest

from jobslug.contracts import JobslugError, SearchQuery
from jobslug.liepin import ENDPOINT, MAX_BYTES, PROTOCOL, SEARCH, PageData, session
from jobslug.search import collect

TOKEN = "fake-secret-8172"
Q = SearchQuery(jobName="后端开发", address="上海")
SCHEMA = {
    "type": "object",
    "properties": {
        "jobName": {"type": "string"},
        "address": {"type": "string"},
        "page": {"type": "number"},
    },
}


def listing(i, company="甲公司", title="后端工程师", location="上海"):
    return {
        "jobId": i,
        "company": company,
        "jobName": title,
        "location": location,
        "jobDetailUrl": f"https://www.liepin.com/job/19{i}.shtml",
    }


def body(rows):
    return {
        "content": [
            {
                "type": "text",
                "text": json.dumps({"code": 0, "data": {"list": rows}}, ensure_ascii=False),
            }
        ]
    }


def replay(pages, *, query=Q, schema=SCHEMA, sse=False, calls=None):
    def request(req):
        assert req.method == "POST" and str(req.url) == ENDPOINT
        assert req.headers["x-user-token"] == TOKEN
        assert "Cookie" not in req.headers
        msg = json.loads(req.content)
        assert TOKEN.encode() not in req.content
        if calls is not None:
            calls.append(msg)
        op = msg["method"]
        if op == "initialize":
            assert msg["params"]["protocolVersion"] == PROTOCOL
            result = {"protocolVersion": PROTOCOL, "capabilities": {"tools": {}}}
        else:
            assert req.headers["MCP-Protocol-Version"] == PROTOCOL
            assert req.headers["mcp-session-id"] == "test-session"
            if op == "notifications/initialized":
                assert "id" not in msg
                return httpx.Response(202)
            if op == "tools/list":
                result = {
                    "tools": [
                        {"name": "user-apply-job", "inputSchema": {}},
                        {"name": SEARCH, "inputSchema": schema},
                    ]
                }
            else:
                assert op == "tools/call"
                page = msg["params"]["arguments"]["page"]
                assert msg["params"] == {
                    "name": SEARCH,
                    "arguments": {"jobName": query.jobName, "address": query.address, "page": page},
                }
                result = pages[page]
                if isinstance(result, httpx.Response):
                    return result
                if isinstance(result, Exception):
                    raise result
        envelope = {"id": msg["id"], "jsonrpc": "2.0", "result": result}
        headers = {"MCP-Session-Id": "test-session", "Set-Cookie": "tracking=ignore"}
        if sse:
            headers["Content-Type"] = "text/event-stream; charset=utf-8"
            content = (
                ':ping\r\n\r\ndata: {"jsonrpc":"2.0","method":"notifications/progress"}\n\nevent: message\ndata: '
                + json.dumps(envelope)
                + "\n\n"
            )
            return httpx.Response(200, text=content, headers=headers)
        return httpx.Response(200, json=envelope, headers=headers)

    async def run():
        async with session(TOKEN, transport=httpx.MockTransport(request)) as client:
            return await collect(query, client.page)

    return asyncio.run(run())


@pytest.mark.parametrize("sse", [False, True])
def test_two_page_pattern(sse):
    # Invented rows. IDs 32-35, and only those IDs, have the target substring.
    rows = [
        listing(
            i,
            f"企业{(i - 1) % 11}" if i < 32 else f"新企业{i}",
            "工程师" if i < 32 else "Java 后端开发",
            f"片区{i}" if i <= 19 else "上海",
        )
        for i in range(1, 36)
    ]
    calls = []
    snap = replay([body(rows[:20]), body(rows[19:])], sse=sse, calls=calls)
    assert [m["method"] for m in calls] == [
        "initialize",
        "notifications/initialized",
        "tools/list",
        "tools/call",
        "tools/call",
    ]
    assert (snap.coverage.rows, snap.coverage.distinct_ids, snap.coverage.display_groups) == (
        36,
        35,
        15,
    )
    assert snap.status == "bounded" and snap.coverage.stop_reason == "budget_reached"
    assert [p.new_ids for p in snap.coverage.pages] == [20, 15]
    assert [(p.page, p.ordinal) for p in snap.jobs[19].sources] == [(0, 20), (1, 1)]
    assert [j.sources[0].page for j in snap.jobs if Q.jobName in j.jobName] == [1] * 4
    assert len({j.jobDetailUrl for j in snap.jobs}) == 35
    assert snap.coverage.total_available is None and snap.coverage.confirmed_filters is None
    assert TOKEN not in snap.model_dump_json()


@pytest.mark.parametrize(
    ("response", "error"),
    [
        (httpx.Response(302, headers={"Location": "https://example.org/"}), "redirect_refused"),
        (httpx.Response(401), "needs_auth"),
        (httpx.Response(429), "rate_limited"),
        (httpx.Response(503), "http_error"),
        (httpx.Response(200, text="<html>login</html>"), "invalid_response"),
        (
            httpx.Response(200, json={"jsonrpc": "2.0", "id": 900, "result": body([])}),
            "invalid_response",
        ),
        (httpx.Response(200, json={"jsonrpc": "2.0", "id": 3, "error": {"code": -1}}), "rpc_error"),
        (
            httpx.Response(200, json={"jsonrpc": "2.0", "id": 3, "error": {"code": 401}}),
            "needs_auth",
        ),
        (
            httpx.Response(
                200, content=b"x" * (MAX_BYTES + 1), headers={"content-type": "application/json"}
            ),
            "response_too_large",
        ),
        (httpx.ReadTimeout("private"), "timeout"),
        (
            {"isError": True, "content": [{"type": "text", "text": "401 Unauthorized"}]},
            "needs_auth",
        ),
        ({"content": [{"type": "text", "text": "401 Unauthorized"}]}, "needs_auth"),
        ({"isError": True, "content": []}, "tool_error"),
        ({"structuredContent": {"code": 429, "data": {"list": []}}}, "rate_limited"),
        ({"structuredContent": {"code": 404, "data": {"list": []}}}, "provider_error"),
        ({"structuredContent": {"code": False, "data": {"list": []}}}, "provider_error"),
        ({"structuredContent": {"code": 200, "data": {"jobs": []}}}, "invalid_response"),
        ({"structuredContent": {"data": {"list": []}}}, "provider_error"),
        (body([{"jobName": "missing id"}]), "invalid_page"),
        (body([listing(1) | {"company": TOKEN}]), "unsafe_response"),
    ],
)
def test_failure_is_not_empty(response, error):
    with pytest.raises(JobslugError) as exc:
        replay([response])
    assert exc.value.code == error
    assert TOKEN not in str(exc.value.public()) and "count" not in exc.value.public()


def test_schema_drift_before_search():
    for schema in [SCHEMA | {"required": ["extra"]}, SCHEMA | {"properties": {}}, None]:
        sent = []
        with pytest.raises(JobslugError, match="incompatible_schema"):
            replay([], schema=schema, calls=sent)
        assert all(m["method"] != "tools/call" for m in sent)


def test_partial_after_auth_failure():
    snap = replay([body([listing(1)]), httpx.Response(403)])
    assert snap.status == "partial" and snap.coverage.pages[-1].error == "needs_auth"
    assert snap.coverage.pages[-1].rows is None and snap.coverage.rows == 1
    assert len(snap.jobs) == 1


def test_only_valid_empty_list_can_stop_as_empty():
    snap = replay([{"structuredContent": {"code": "200", "data": {"list": []}}}])
    assert snap.status == "empty" and len(snap.coverage.pages) == 1
    snap = replay([body([listing(1)]), body([])])
    assert snap.coverage.stop_reason == "empty_page" and snap.status == "bounded"


def test_stop_on_no_progress_and_keep_conflicts():
    first = listing("007") | {"salary": "12-16k", "jobType": 1}
    other = first | {"salary": "60k", "location": "北京"}
    snap = replay([body([first]), body([other])], query=Q.model_copy(update={"max_pages": 5}))
    assert snap.status == "partial" and snap.coverage.stop_reason == "no_new_ids"
    job = snap.jobs[0]
    assert job.jobId == "007" and job.jobType == 1 and job.salary == "12-16k"
    assert job.differences[0].changes == {"salary": "60k", "location": "北京"}
    assert job.differences[0].source.page == 1
    repeated = replay([body([first]), body([first])])
    assert repeated.coverage.stop_reason == "no_new_ids" and not repeated.jobs[0].differences


def test_normalize_for_display_only():
    snap = replay(
        [
            body(
                [
                    listing(1, "ＡＢＣ", " JAVA   工程师 "),
                    listing(2, "abc", "java 工程师", "浦东新区"),
                    listing(3, "某大型企业"),
                    listing(4, "某大型企业"),
                ]
            ),
            body([]),
        ]
    )
    assert snap.groups == [["1", "2"], ["3"], ["4"]]
    assert snap.jobs[0].company == "ＡＢＣ"
    assert snap.jobs[1].location == "浦东新区"


def test_reject_untrusted_rows_without_losing_good_ones():
    bad = [
        "javascript:void(0)",
        "https://www.liepin.com@bad.com/job/1.shtml",
        "https://www.liepin.com.evil/job/1.shtml",
        "https://www.liepin.com/redirect",
        "http://www.liepin.com/job/1.shtml",
    ]
    rows = [listing(i) | {"jobDetailUrl": u} for i, u in enumerate(bad)]
    snap = replay(
        [
            body([*rows, {}, None, listing(42) | {"token": "fake", "companyLogo": "remote"}]),
            body([]),
        ]
    )
    assert snap.status == "partial" and snap.coverage.invalid_rows == len(bad) + 2
    assert len(snap.jobs) == 1 and snap.jobs[0].jobId == "42"
    assert "companyLogo" not in snap.model_dump_json() and "fake" not in snap.model_dump_json()


def test_first_page_survives_schema_failure():
    async def reader(q, page):
        return PageData([listing("003")] if not page else [None], "0")

    snap = asyncio.run(collect(Q, reader))
    assert snap.status == "partial" and snap.coverage.pages[-1].error == "invalid_page"


@pytest.mark.parametrize(
    "bad",
    [
        {"cv": "text"},
        {"page": 2},
        {"jobName": "hi@example.com"},
        {"jobName": "名字＠example.com"},
        {"jobName": "LIEPIN_MCP_TOKEN=fixture"},
        {"address": "１３８ ００００ ００００"},
        {"address": "https://example.org"},
        {"max_pages": 0},
        {"max_pages": 6},
        {"max_pages": True},
        {"token": "secret"},
    ],
)
def test_no_free_form_provider_parameters(bad):
    with pytest.raises(ValueError):
        SearchQuery.model_validate(Q.model_dump() | bad)


def test_inconsistent_structured_and_text_blocks_are_not_authoritative():
    one = body([listing(1)])
    with pytest.raises(JobslugError, match="inconsistent_response"):
        replay([one | {"structuredContent": {"code": 0, "data": {"list": []}}}])


def test_nested_escaped_token_cannot_reach_output():
    payload = body([listing(1) | {"company": TOKEN}])
    payload["content"][0]["text"] = payload["content"][0]["text"].replace("fake-", r"\u0066ake-")
    with pytest.raises(JobslugError, match="unsafe_response"):
        replay([payload])
