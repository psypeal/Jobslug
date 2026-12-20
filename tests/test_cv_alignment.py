"""One fictional pool. Swap evidence without changing the query or preferences."""

import asyncio
import copy
import json
from itertools import permutations

import pytest

from benchmarks.cv_compare import measure, profiles
from jobslug.contracts import SearchQuery
from jobslug.liepin import PageData
from jobslug.profile import Options, Profile, Skill
from jobslug.ranking import rank_jobs
from jobslug.search import collect
from jobslug.service import Jobslug, RankRequest


def job(key="a", title="后端工程师", **fields):
    return {
        "jobId": key,
        "jobName": title,
        "company": "演示" + key,
        "location": "上海",
        "workYears": "3年以上",
        "education": "本科",
        **fields,
    }


def pool(*rows):
    async def read(query, number):
        return PageData(list(rows), "0")

    query = SearchQuery(jobName="后端开发", address="上海", max_pages=1)
    return asyncio.run(collect(query, read, source="demo"))


def rank(*rows, **changes):
    data = profiles()["java_4y"].model_dump()
    return rank_jobs(pool(*rows), Options.model_validate(data | changes))


def test_one_variable_at_a_time_and_deterministic_positions():
    rows = [job(), job("c", "Ｊａｖａ 后端开发"), job("b", "服务端研发（量化平台）")]
    cases = profiles()
    for order in permutations(rows):
        snap = pool(*order)
        result = {k: rank_jobs(snap, opts) for k, opts in cases.items()}
        assert (
            result["discovery"]["shortlist"] == result["backend_4y"]["shortlist"] == ["a", "b", "c"]
        )
        assert all(card["cv_alignment"] is None for card in result["discovery"]["jobs"].values())
        assert result["quant_4y"]["shortlist"] == ["b", "a", "c"]
        assert result["backend_2y"]["excluded"] == ["a", "b", "c"]
        java = result["java_4y"]
        assert java["shortlist"] == ["c", "a", "b"]
        assert java["ordering"] == [
            {
                "jobId": "c",
                "ahead_of": "a",
                "by": "cv_alignment",
                "values": ["explicit", "unconfirmed"],
                "criteria": ["Java"],
            },
            {"jobId": "a", "ahead_of": "b", "by": "stable_id_tie"},
        ]
        card = java["jobs"]["c"]
        assert card["evidence_scope"] == "summary_only"
        assert card["cv_alignment"] == {
            "level": "explicit",
            "matches": [
                {"criterion": "Java", "field": "jobName", "basis": "title", "cv_refs": ["P1"]}
            ],
        }
        assert any(
            c["criterion"] == "Java"
            and c["job_value"] == rows[1]["jobName"]
            and c["cv_refs"] == ["P1"]
            for c in card["evidence"]
        )
        assert all(r["preference_order"] == [] for r in result.values())


@pytest.mark.parametrize(
    "fields",
    [
        {"jobName": "JavaScript 后端工程师"},
        {"jobName": "JavaEE 后端开发"},
        {"jobName": "非 Java 后端工程师"},
        {"jobName": "后端开发（对接 Java 团队）"},
        {"company": "Java 招聘", "industry": "Java"},
        {"description": "对接 Java 小组，调用第三方 API"},
        {"description": "Java Java Java Java"},
        {"description": "不使用 Java 开发"},
        {"description": "了解 Java 培训项目"},
        {"jobName": "Java 后端工程师", "description": "不要求 Java"},
    ],
)
def test_incidental_negative_or_wrong_field_is_neutral(fields):
    out = rank(job(), job("b") | fields)
    assert out["shortlist"][0] == "a"
    assert out["jobs"]["b"]["cv_alignment"] == {"level": "unconfirmed", "matches": []}


def test_strength_of_best_evidence_not_a_keyword_count():
    cv = profiles()["java_4y"].cv.model_dump()
    cv["skills"].extend(
        [
            {"name": "java", "ref": "P2"},
            {"name": "Redis", "ref": "P3"},
            {"name": "工程师", "ref": "generic"},
            {"name": "服务端", "ref": "generic"},
        ]
    )
    out = rank(
        job("e", "Java Java Redis 服务端工程师"),
        job("d", requirements="Java 3年以上"),
        job("c", description="负责使用 Java 开发服务"),
        job("b", requirements="有 Java 经验优先"),
        job("a", "服务端工程师"),
        cv=cv,
    )
    assert out["shortlist"] == ["d", "e", "b", "c", "a"]
    assert [c["by"] for c in out["ordering"]] == [
        "stable_id_tie",
        "cv_alignment",
        "stable_id_tie",
        "cv_alignment",
    ]
    matched = {key: card["cv_alignment"]["matches"] for key, card in out["jobs"].items()}
    assert matched["a"] == []
    assert matched["d"][0]["basis"] == "requirement"
    assert matched["e"][0]["cv_refs"] == ["P1", "P2"]
    assert matched["b"][0]["basis"] == "preferred"
    assert matched["c"][0]["basis"] == "duty"
    assert "generic" not in json.dumps(matched)


def test_explicit_preferences_role_and_hard_conditions_still_win():
    cv = profiles()["java_4y"].cv.model_dump()
    cv["skills"].append({"name": "Redis", "ref": "P2"})
    out = rank(
        job("a", "Java 后端开发"),
        job("b", "服务端开发", description="使用 Redis"),
        job("c", "Java 全栈开发", description="使用 Redis"),
        job("d", "Java 后端开发", workYears="5年以上"),
        job("e", "Java 后端开发", requirements="必须熟悉 Kafka"),
        job("f", "Java 后端开发", location="普陀区"),
        job("g", "Java 开发"),
        job("h", "Java 后端开发", education="硕士"),
        cv=cv,
        preferences=["Redis"],
        allow_adjacent=True,
    )
    assert out["shortlist"] == ["b", "a", "c"]
    assert [p["by"] for p in out["ordering"]] == ["preference", "role_fit"]
    assert out["jobs"]["b"]["cv_alignment"]["matches"] == []  # Redis counted once.
    assert out["needs_review"] == ["e", "f", "g"] and out["excluded"] == ["d", "h"]
    assert rank(job(), must_have=["Java"])["needs_review"] == ["a"]


def test_variant_never_lends_a_sibling_its_cv_evidence():
    out = rank(
        job("a", company="演示"),
        job("b", company="演示", description="负责 Java 服务端开发"),
        job("c", company="演示", requirements="Java", location="北京"),
        job("d", company="演示", requirements="Java", location="普陀区"),
    )
    assert out["shortlist"] == ["b"] and out["variants"] == {"b": ["a"]}
    assert out["jobs"]["a"]["cv_alignment"]["level"] == "unconfirmed"
    assert out["needs_review"] == ["d"] and out["excluded"] == ["c"]


def test_zero_duration_is_never_a_positive_presence_claim():
    cv = Profile(
        version="zero",
        skills=[
            Skill(name="Java", ref="P1", months=0, confirmed_total=True),
            Skill(name="Java", ref="P2"),
            Skill(name="后端开发", ref="W1", months=0),
        ],
    )
    row = job("a", "Java 后端工程师", workYears=None, education=None)
    assert rank(row, cv=cv)["needs_review"] == ["a"]
    assert rank(row, cv=cv, must_have=["Java"])["needs_review"] == ["a"]
    assert rank(row | {"requirements": "Java 3年以上"}, cv=cv)["excluded"] == ["a"]


def test_rerank_an_existing_run_without_credentials_or_persisting_cv():
    service = Jobslug(demo=True)
    snap = asyncio.run(service.search_jobs(SearchQuery(jobName="后端开发", address="上海")))
    before = snap.model_dump_json()

    def request(key):
        return service.rank_jobs(RankRequest(run_id=snap.run_id, cv=profiles()[key].cv))

    first = request("java_4y")
    assert first["shortlist"] == ["B", "A"]
    second = request("quant_4y")
    assert second["shortlist"] == []
    assert first == request("java_4y")
    assert service._runs[snap.run_id].model_dump_json() == before
    assert "fictional-" not in before


def test_position_comparison_handles_representative_changes_and_omits_content():
    rows = [
        job("aaa", company="private-demo"),
        job("bbb", company="private-demo", description="使用 Java 开发"),
        job("ccc", "Java 后端开发"),
    ]
    snap = pool(*rows)
    options = profiles()["java_4y"]
    new = rank_jobs(snap, options)
    old = copy.deepcopy(new)
    old["shortlist"] = ["aaa", "ccc"]
    old["variants"] = {"aaa": ["bbb"]}
    report = measure(snap, options, old, new)
    assert report["new_shortlist_in_previous_group_positions"] == [2, 1]
    assert report["changed_decisions"] == 0
    assert not any(
        x in json.dumps(report) for x in ("aaa", "bbb", "ccc", "private-demo", snap.run_id)
    )
    with pytest.raises(ValueError, match="profile"):
        measure(snap, profiles()["quant_4y"], old, new)
    with pytest.raises(ValueError, match="snapshot"):
        measure(pool(*rows), options, old, new)
    with pytest.raises(ValueError, match="grouping"):
        measure(snap, options, old | {"variants": {"ccc": ["bbb"]}}, new)
