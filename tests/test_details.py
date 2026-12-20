"""Fictional page observations only. No links are followed."""

import asyncio
import itertools
import json
from contextlib import asynccontextmanager

import httpx
import pytest
from mcp.shared.memory import create_connected_server_and_client_session
from pydantic import ValidationError

import jobslug.service as api
from benchmarks.cv_compare import profiles
from benchmarks.detail_demo import compare, example, snapshot
from jobslug.contracts import JobslugError
from jobslug.liepin import PageData
from jobslug.mcp_server import create_server
from jobslug.profile import Options
from jobslug.ranking import rank_jobs


def run(rows, details, profile="java_4y", **kwargs):
    options = Options(cv=profiles()[profile].cv, details=details, **kwargs)
    return rank_jobs(asyncio.run(snapshot(rows)), options)


def checks(card):
    return {c["criterion"]: c for c in card["evidence"]}


def test_detail_comparison_and_anchored_review_order():
    expected = {
        "backend_4y": ("ABC", "BAC", "title_and_duties"),
        "java_4y": ("CAB", "ABC", "cv_alignment"),
        "quant_4y": ("BAC", "BAC", "cv_alignment"),
        "backend_2y": ("C", "C", None),
    }
    report = compare()
    assert set(report) == set(expected)
    for name, (summary, review, first) in expected.items():
        item = report[name]
        assert item["summary_shortlist"] == list(summary)
        assert item["detail_shortlist"] == []
        assert item["review_order"] == list(review)
        assert item["decisive_checks"] == ([first, "role_fit"] if first else [])
        assert item["excluded"] == ([] if first else ["A", "B"])
    rows, details = example()
    result = run(rows, details)
    a, b, c = result["jobs"].values()
    assert a["location"] == "上海-张江" and a["detail_observation"]["location"] == "上海-浦东新区"
    assert a["cv_alignment"]["matches"] == [
        {"criterion": "Java", "field": "description", "basis": "duty", "cv_refs": ["P1"]}
    ]
    assert checks(a)["Redis"]["verdict"] == checks(a)["Spring Boot"]["verdict"] == "unknown"
    assert checks(b)["Python"]["verdict"] == "unknown"
    assert checks(b)["后端开发"]["verdict"] == "unknown"
    assert checks(b)["experience"]["verdict"] == "supported"
    assert not any("因子" in str(e["job_value"]) for e in b["evidence"])
    assert c["role_fit"] == "uncertain" and c["role_family"] == "frontend"
    assert checks(c)["role"]["field"] == "description"
    assert checks(c)["experience_consistency"]["verdict"] == "unknown"
    assert c["cv_alignment"]["matches"][0]["basis"] == "preferred"
    assert c["cv_alignment"]["level"] == "contextual"
    for card in (a, b, c):
        assert checks(card)["detail"]["verdict"] == "unknown"
        assert "description" not in card and "requirements" not in card


def test_reranking_is_local_to_the_request_and_invariant_to_order():
    rows, details = example()
    for ordering in itertools.permutations(rows):
        pool = asyncio.run(snapshot(list(ordering)))
        before = pool.model_dump_json()
        summary = rank_jobs(pool, profiles()["java_4y"])
        for name, expected in (("java_4y", "ABC"), ("quant_4y", "BAC"), ("java_4y", "ABC")):
            opts = Options(cv=profiles()[name].cv, details=details[::-1])
            data = rank_jobs(pool, opts)
            assert data["review_groups"] == [[i] for i in expected]
            assert data["needs_review"] == ["A", "B", "C"] and not data["shortlist"]
            assert data["review_ordering"][0]["criteria"] == (
                ["Java"] if name == "java_4y" else ["量化平台"]
            )
        assert pool.model_dump_json() == before
        assert rank_jobs(pool, profiles()["java_4y"]) == summary
        assert summary["shortlist"] == ["C", "A", "B"]


def test_complete_evidence_can_qualify_but_cannot_promote_an_unread_variant():
    rows, details = example()
    variant = rows[1] | {"company": rows[0]["company"], "jobName": rows[0]["jobName"]}
    detail = details[0] | {"status": "complete", "requirements": "精通 Java，有 Redis 项目经验优先"}
    good = run([rows[0], variant], [detail])
    assert good["shortlist"] == ["A"] and good["review_groups"] == [["B"]]
    assert good["details_required"] and good["variants"] == {}
    assert good["jobs"]["B"]["evidence_scope"] == "summary_only"
    assert good["jobs"]["B"]["detail_observation"] is None
    assert checks(good["jobs"]["B"])["detail"]["verdict"] == "unknown"
    assert run(rows, [], require_details=True)["shortlist"] == []
    assert run(rows, [detail | {"status": "transient"}])["shortlist"] == []
    assert run(rows, [detail | {"location": "北京"}])["shortlist"] == []
    assert run(rows, [detail | {"requirements": "精通 Java，必须熟悉 Redis"}])["shortlist"] == []


def test_uninspected_title_cannot_displace_a_reviewed_group_or_a_variant():
    rows, details = example()
    shadow = rows[2] | {
        "jobId": "0",
        "jobDetailUrl": "https://www.liepin.com/job/fiction-other.shtml",
    }
    data = run([shadow, *rows], details)
    assert data["review_groups"] == [["A"], ["B"], ["C", "0"]]
    assert data["jobs"]["0"]["detail_observation"] is None
    two = run(rows, details[:2])
    assert two["review_groups"] == [["A"], ["B"], ["C"]]
    assert two["review_ordering"][-1]["by"] == "detail_evidence"


@pytest.mark.parametrize("status", ["partial", "unavailable"])
def test_incomplete_page_contributes_no_claims(status):
    rows, details = example()
    detail = {"status": status, "jobId": "A", "jobDetailUrl": rows[0]["jobDetailUrl"]}
    result = run(rows, [detail])
    assert result["shortlist"] == []
    assert result["jobs"]["A"]["detail_observation"]["status"] == status
    assert result["jobs"]["A"]["cv_alignment"]["matches"] == []
    with pytest.raises(ValidationError):
        run(rows, [details[0] | {"status": status}])


@pytest.mark.parametrize(
    "changed",
    [
        {"company": "错误企业"},
        {"jobName": "其他职位"},
        {"jobId": "B"},
        {"jobDetailUrl": "https://www.liepin.com/job/another.shtml"},
        {"jobId": "missing"},
    ],
)
def test_wrong_identity_cannot_supply_evidence(changed):
    rows, details = example()
    with pytest.raises(JobslugError, match=r"detail_mismatch|unknown_job"):
        run(rows, [details[0] | changed])


@pytest.mark.parametrize(
    "changed",
    [
        {"description": "   "},
        {"requirements": None},
        {"next_heading": None},
        {"next_heading": "点击申请"},
        {"company": None},
        {"description": "开发…"},
        {"requirements": "登录后查看"},
        {"status": "redirected"},
        {"description": "A\x00B"},
        {"jobDetailUrl": "https://bad.example/job/test.shtml"},
        {"jobDetailUrl": "https://www.liepin.com/job/test.shtml?access=example"},
        {"jobDetailUrl": "https://www.liepin.com/job/test.shtml#apply"},
        {"requirements": "X" * 2001},
        {"token": "fake"},
    ],
)
def test_detail_validation(changed):
    _, details = example()
    with pytest.raises(ValidationError):
        Options(details=[details[0] | changed])


def test_cannot_replace_existing_evidence_or_mix_ambiguous_links():
    rows, details = example()
    with pytest.raises(JobslugError, match="conflicting_evidence"):
        run([rows[0] | {"requirements": "必须会 Python"}], details[:1])
    with pytest.raises(JobslugError, match="conflicting_evidence"):
        run([rows[0], rows[0] | {"location": "徐汇区"}], details[:1])
    with pytest.raises(JobslugError, match="detail_mismatch"):
        run([rows[0], rows[0] | {"jobId": "D"}], details[:1])
    with pytest.raises(ValidationError):
        Options(details=details * 2)
    with pytest.raises(ValidationError):
        api.Pipeline.model_validate(
            {"query": {"jobName": "后端", "address": "上海"}, "options": {"details": details}}
        )


def test_title_cannot_promote_conflicting_duties_even_with_an_agent_note():
    rows, details = example()
    for fit in ("direct", "adjacent"):
        note = {"field": "jobName", "quote": "后端工程师", "fit": fit, "reason": "Title only."}
        with pytest.raises(JobslugError, match="conflicting_evidence"):
            run(rows, details, assessments=[{"jobId": "C", "role": note}], allow_adjacent=True)


@pytest.mark.parametrize(
    ("duties", "fit"),
    [
        ("负责前端架构设计，与后端团队协作", "uncertain"),
        ("负责前端性能调优，调用后端接口", "uncertain"),
        ("Build frontend components. Collaborate with backend services.", "uncertain"),
        ("开发服务端系统，负责前端页面研发", "adjacent"),
        ("维护后端服务，和前端联调", "direct"),
        ("负责开发微服务，不负责前端页面", "direct"),
        ("有前端开发经验者优先", "direct"),
    ],
)
def test_frontend_responsibilities_are_distinct_from_collaboration_or_optional_skills(duties, fit):
    rows, details = example()
    detail = details[0] | {"description": duties, "status": "complete", "requirements": "Java"}
    result = run(rows, [detail])
    assert result["jobs"]["A"]["role_fit"] == fit
    assert result["shortlist"] == (["A"] if fit == "direct" else [])


def test_qualification_lists_and_alternatives():
    rows, details = example()

    def inspect(text):
        detail = details[0] | {"status": "complete", "requirements": text}
        return run(rows, [detail])["jobs"]["A"]

    assert checks(inspect("1、熟悉 Java、Redis，并了解实现原理"))["Redis"]["verdict"] == "unknown"
    assert "Redis" not in checks(inspect("精通 Java，有 Redis 经验优先"))
    alt = inspect("熟悉 Java、Python 其中之一")
    assert alt["decision"] == "needs_review" and "Python" not in checks(alt)
    assert inspect("至少5年工作经验")["decision"] == "excluded"
    assert inspect("至少3年工作经验")["decision"] == "supported"
    assert inspect("至少3年后端开发经验")["decision"] == "needs_review"
    rows[0]["workYears"] = "经验不限"
    conflict = checks(inspect("计算机或相关专业，1年以上相关工作经验"))
    assert conflict["experience_consistency"]["job_value"] == "1年以上相关工作经验"


@pytest.mark.parametrize(
    ("summary", "qualification", "decision"),
    [
        ("本科", "本科及以上学历，精通 Java", "supported"),
        ("本科以上", "本 科 以上 学历，熟悉 Java", "supported"),
        ("本科", "计算机相关专业，本科及以上学历", "needs_review"),
        ("本科", "全日制本科及以上学历", "needs_review"),
        ("硕士", "本科及以上学历", "needs_review"),
        ("本科", "硕士及以上学历", "needs_review"),
        ("硕士", "硕士及以上学历", "excluded"),
        (None, "硕士及以上学历", "excluded"),
    ],
)
def test_degree_repetition_never_establishes_a_major_or_resolves_a_conflict(
    summary, qualification, decision
):
    rows, details = example()
    detail = details[0] | {"status": "complete", "requirements": qualification}
    card = run([rows[0] | {"education": summary}], [detail])["jobs"]["A"]
    assert card["decision"] == decision
    if decision == "supported":
        assert checks(card)["education"]["cv_refs"] == ["E1"]
        assert checks(card)["education"]["field"] == "requirements"


def test_generic_qualifications_give_no_specialty_credit_and_js_is_separate():
    rows, details = example()
    requirements = "本科及以上学历，3年以上工作经验，精通 JavaScript 技术"
    detail = details[0] | {"status": "complete", "requirements": requirements}
    general = run(rows, [detail], "backend_4y")["jobs"]["A"]
    assert general["cv_alignment"]["level"] == "unconfirmed"
    java = run(rows, [detail])["jobs"]["A"]
    assert java["decision"] == "needs_review"
    assert checks(java)["JavaScript"]["verdict"] == "unknown"
    assert java["cv_alignment"]["level"] == "contextual"


def test_mcp_detail_rerank_sends_no_observations_or_cv_to_provider(monkeypatch):
    rows, details = example()
    calls = []

    @asynccontextmanager
    async def fake_session(token):
        class Reader:
            async def page(self, query, page):
                calls.append((query.model_dump(), page))
                return PageData(rows, "0")

        yield Reader()

    def deny_network(*args, **kwargs):
        raise AssertionError("No browser or other network client.")

    monkeypatch.setattr(api, "session", fake_session)
    monkeypatch.setattr(httpx, "AsyncClient", deny_network)

    async def exercise():
        async with create_connected_server_and_client_session(
            create_server(token="fictional")
        ) as client:
            query = {"jobName": "后端开发", "address": "上海", "max_pages": 1}
            snap = (await client.call_tool("search_jobs", query)).structuredContent
            args = {"run_id": snap["run_id"], "cv": profiles()["java_4y"].cv.model_dump()}
            for observations in (details, [], details):
                result = await client.call_tool("rank_jobs", args | {"details": observations})
                assert not result.isError
                local = api.LocalRank.model_validate(
                    {"snapshot": snap, "options": {"cv": args["cv"], "details": observations}}
                )
                assert rank_jobs(local.snapshot, local.options) == result.structuredContent
                assert result.structuredContent["shortlist"] == (
                    [] if observations else ["C", "A", "B"]
                )
            wrong = [details[0] | {"company": "PRIVATE-TEST-MARKER"}]
            failed = await client.call_tool("rank_jobs", args | {"details": wrong})
            assert failed.isError and "PRIVATE-TEST-MARKER" not in json.dumps(
                failed.structuredContent
            )
            assert calls == [(query, 0)]

    asyncio.run(exercise())
