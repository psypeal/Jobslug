"""Regression examples use invented postings and offline comparisons only."""

import asyncio
import itertools

import pytest

from jobslug.contracts import Job, JobslugError, Position, SearchQuery
from jobslug.criteria import location
from jobslug.geography import resolve_location
from jobslug.liepin import PageData
from jobslug.profile import Options, RoleNote
from jobslug.ranking import rank_jobs
from jobslug.roles import classify_role
from jobslug.search import collect


def posting(title, city="上海", *, key="A", company=None, **fields):
    return Job(
        jobId=key,
        jobName=title,
        location=city,
        company=company or "企业" + key,
        sources=[Position(page=0, ordinal=1)],
        **fields,
    )


def rank(rows, **kwargs):
    async def read(query, page):
        return PageData([j.model_dump(exclude={"sources", "differences"}) for j in rows], "0")

    snap = asyncio.run(
        collect(SearchQuery(address="上海", jobName="后端开发", max_pages=1), read, source="demo")
    )
    return rank_jobs(snap, Options(**kwargs))


@pytest.mark.parametrize(
    ("raw", "city", "basis"),
    [
        ("上海市", "上海", "explicit_city"),
        ("Ｓｈａｎｇｈａｉ", "上海", "explicit_city"),
        ("上海市徐汇区", "上海", "explicit_city"),
        ("上海市（静安区）", "上海", "explicit_city"),
        ("上海-南京西路", "上海", "explicit_city"),
        ("上海-北京东路", "上海", "explicit_city"),
        ("中国·上海市·浦东新区", "上海", "explicit_city"),
        ("上海/宝山区", "上海", "explicit_city"),
        ("上海-普陀区", "上海", "explicit_city"),
        ("浙江省舟山市普陀区", "舟山", "explicit_city"),
        ("上海市-黄浦区-人民广场", "上海", "explicit_city"),
        ("浦东新区-张江", "上海", "district"),
        ("徐汇区", "上海", "district"),
        ("上海-中山公园", "上海", "explicit_city"),
        ("长宁区", "上海", "district"),
        ("西湖区-杭州", "杭州", "explicit_city"),
        ("浙江省杭州市余杭区", "杭州", "explicit_city"),
        ("海淀区", "北京", "district"),
        ("深圳市南山区", "深圳", "explicit_city"),
        ("宝安区", "深圳", "district"),
        ("滨江区", "杭州", "district"),
        ("上海-北京", "上海", "conflicting"),
        ("北京-徐汇区", "上海", "conflicting"),
        ("上海/杭州", "上海", "conflicting"),
        ("上海市-浙江省杭州市", "上海", "conflicting"),
        ("江苏省上海市徐汇区", "上海", "conflicting"),
        ("上海、北京", "上海", "unknown"),
        ("上海或深圳", "上海", "unknown"),
        ("上海-远程", "上海", "unknown"),
        ("长宁", "上海", "unknown"),
        ("高新区", "上海", "unknown"),
        ("南京西路", "上海", "unknown"),
        ("上海路", "上海", "unknown"),
        ("任意地点", "上海", "unknown"),
        (None, "上海", "unknown"),
    ],
)
def test_geography_evidence_and_raw_text(raw, city, basis):
    place, check = location(posting("工程师", raw), city)
    assert place.basis == basis
    assert check.job_value == raw
    if basis in ("district", "explicit_city"):
        assert place.city == city and check.verdict == "supported"
    else:
        assert check.verdict == "unknown" and place.city is None


def test_all_shanghai_districts_and_no_query_based_disambiguation():
    for d in "黄浦 徐汇 长宁 静安 虹口 杨浦 闵行 嘉定 浦东新 金山 松江 青浦 奉贤 崇明".split():
        raw = d + "区"
        inferred = resolve_location(raw, "上海")
        assert inferred.city == "上海" and inferred.district == raw and inferred.basis == "district"
        assert resolve_location(raw, "杭州") == inferred
        assert location(posting("工程师", raw), "上海", True)[1].verdict == "unknown"
        assert location(posting("工程师", raw), "杭州")[1].verdict == "unknown"
    assert location(posting("工程师", "上海-金虹桥"), "Shanghai")[1].verdict == "supported"
    assert location(posting("工程师", "北京-朝阳区"), "上海市")[1].verdict == "conflict"


@pytest.mark.parametrize(
    ("district", "parents"),
    [
        ("普陀区", {"上海", "舟山"}),
        ("宝山区", {"上海", "双鸭山"}),
        ("通州区", {"北京", "南通"}),
        ("朝阳区", {"北京", "长春"}),
        ("南山区", {"深圳", "鹤岗"}),
        ("西湖区", {"杭州", "南昌"}),
        ("龙华区", {"深圳", "海口"}),
    ],
)
def test_homonyms_require_explicit_parent(district, parents):
    for city in parents:
        place = resolve_location(district, city)
        assert (
            set(place.candidates) == parents and place.basis == "ambiguous" and place.city is None
        )
        assert location(posting("工程师", district), city)[1].verdict == "unknown"
        assert resolve_location(city + "市" + district, city).city == city


@pytest.mark.parametrize(
    ("title", "fit", "family"),
    [
        ("微服务开发工程师", "direct", "backend"),
        ("游戏服务器端开发", "direct", "backend"),
        ("后台开发工程师", "direct", "backend"),
        ("Server-side Engineer", "direct", "backend"),
        ("Golang 开发工程师", "uncertain", "development"),
        ("Java 软件工程师", "uncertain", "development"),
        ("高级Java开发工程师", "uncertain", "development"),
        ("AI Agent 研发工程师", "uncertain", "unspecified"),
        ("JavaScript工程师", "uncertain", "unspecified"),
        ("Goose developer", "uncertain", "unspecified"),
        ("后端产品经理", "unrelated", "other_specialty"),
        ("Java 测试开发工程师", "unrelated", "other_specialty"),
        ("数字IC后端设计工程师", "unrelated", "chip_design"),
        ("ASIC Back-End Engineer", "unrelated", "chip_design"),
        ("前端开发工程师", "unrelated", "frontend"),
        ("高级全栈工程师", "adjacent", "full_stack"),
        ("前后端研发", "adjacent", "full_stack"),
        ("Full Stack Developer", "adjacent", "full_stack"),
        ("SLAM算法工程师", "unrelated", "other_specialty"),
        ("文档开发工程师", "unrelated", "other_specialty"),
        ("AI产品经理", "unrelated", "other_specialty"),
        ("Android开发工程师", "unrelated", "other_specialty"),
    ],
)
def test_backend_role_families(title, fit, family):
    match = classify_role(posting(title), "后端开发")
    assert (match.fit, match.family) == (fit, family)
    assert match.quote == title and match.field == "jobName"


@pytest.mark.parametrize(
    "duty",
    [
        "负责交易微服务的开发",
        "开发订单后端服务",
        "实现服务端 API",
        "维护分布式服务",
        "服务端接口设计",
        "Build RESTful APIs",
        "Develop backend services",
    ],
)
def test_responsibilities_can_resolve_a_nonliteral_title(duty):
    j = posting("平台开发工程师", description="团队介绍；" + duty + "。福利")
    match = classify_role(j, "后端开发")
    assert match.fit == "direct" and match.field == "description" and match.quote == duty
    assert not match.corroborated


@pytest.mark.parametrize(
    "duty",
    [
        "对接后端服务",
        "无需负责后端开发",
        "熟悉微服务开发优先",
        "与服务端团队联调接口",
        "设计应用，调用后端服务",
        "Collaborate with engineers to build backend services",
        "Do not build backend services",
        "负责设计前端页面",
        "微服务经验加分",
    ],
)
def test_contextual_mentions_are_insufficient(duty):
    assert classify_role(posting("Java开发工程师", description=duty), "后端").fit == "uncertain"


def test_evidence_conflicts_and_agent_boundaries():
    for title in ["前端工程师", "产品经理"]:
        assert classify_role(posting(title, description="设计后端服务"), "后端").fit == "uncertain"
    assert (
        classify_role(posting("后端开发", description="不负责后端开发"), "后端").fit == "uncertain"
    )
    assert (
        classify_role(posting("Go开发工程师", requirements="Java，微服务"), "后端").fit
        == "uncertain"
    )
    assert classify_role(posting("数字后端工程师"), "数字后端工程师").fit == "direct"
    assert classify_role(posting("产品经理"), "产品经理").fit == "direct"
    for field, quote in [("industry", "互联网"), ("jobName", "Java"), ("description", "Java")]:
        with pytest.raises(JobslugError, match="invalid_evidence"):
            classify_role(
                posting("Java开发工程师", industry="互联网", description="使用 Java"),
                "后端开发",
                RoleNote(field=field, quote=quote, reason="unsupported", fit="direct"),
            )


def test_explicit_city_wins_equal_tie_but_never_overrides_preference():
    a = posting("服务端工程师", "浦东新区", key="1", description="使用 Redis")
    b = posting("后端开发", "上海-徐汇区", key="2")
    data = rank([a, b])
    assert data["shortlist"] == ["2", "1"]
    assert data["ordering"][0]["by"] == "direct_evidence"
    assert data["jobs"]["1"]["location"] == "浦东新区"
    assert data["jobs"]["1"]["location_resolution"]["basis"] == "district"
    assert rank([a, b], preferences=["Redis"])["shortlist"] == ["1", "2"]
    assert rank([a, b], require_explicit_city=True)["needs_review"] == ["1"]
    assert rank([a, b], cv={"version": "no facts"})["shortlist"] == []


def test_concrete_duties_beat_title_ties_without_spurious_keyword_credit():
    a = posting("后端工程师", "上海", key="1", description="后端 后端 后端 Kafka")
    b = posting("服务端研发", "上海", key="2", description="负责设计订单微服务")
    data = rank([a, b])
    assert data["shortlist"] == ["2", "1"] and data["ordering"][0]["by"] == "title_and_duties"
    assert rank([a, b], preferences=["Kafka"])["shortlist"] == ["1", "2"]


def test_review_groups_survive_permutation_without_merging_different_source_ids():
    rows = [
        posting("后端工程师", "普陀区", key="a", company="同一企业"),
        posting("后端工程师", "宝山区", key="b", company="同一企业"),
        posting("Golang开发工程师", key="c"),
        posting("全栈工程师", key="d"),
        posting("项目助理", key="e"),
    ]
    for shuffled in itertools.permutations(rows):
        result = rank(shuffled)
        assert result["shortlist"] == []
        assert result["review_groups"] == [["a", "b"], ["d"], ["c"], ["e"]]
        assert result["needs_review"] == ["a", "b", "c", "d", "e"]
