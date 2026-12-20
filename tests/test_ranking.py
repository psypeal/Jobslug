import asyncio
import itertools
import json
from pathlib import Path

import pytest

from jobslug.contracts import TTL, JobslugError, SearchQuery
from jobslug.liepin import PageData
from jobslug.profile import Options, Period, Profile, duration
from jobslug.ranking import rank_jobs
from jobslug.search import Snapshot, collect
from jobslug.service import Jobslug, RankRequest, example

PROF = {
    "version": "cv-1",
    "skills": [
        {"name": "Java", "ref": "Project A"},
        {"name": "Redis", "ref": "Project B"},
        {"name": "Spring Boot", "ref": "Project B"},
    ],
}
QUERY = SearchQuery(jobName="后端开发", address="上海", max_pages=1)


def job(key="A", title="Java 后端工程师", **extra):
    return {
        "jobId": key,
        "jobName": title,
        "company": "企业" + key,
        "location": "上海-徐汇区",
        "jobDetailUrl": f"https://www.liepin.com/job/19{key}.shtml",
        **extra,
    }


def snapshot(*rows, query=QUERY):
    async def read(q, n):
        return PageData(list(rows), "0")

    return asyncio.run(collect(query, read))


def result(*rows, cv=PROF, **kwargs):
    return rank_jobs(snapshot(*rows), Options.model_validate({"cv": cv, **kwargs}))


def checks(output, key="A"):
    return {e["criterion"]: e for e in output["jobs"][key]["evidence"]}


def test_design_acceptance_and_permutations():
    spec = json.loads(
        (Path(__file__).parents[1] / "docs/architecture/cv-ranking-example.json").read_text()
    )
    fixture = example()
    opts = Options.model_validate(fixture["options"])
    expected = spec["expected"]
    rows = {j["jobId"]: j for page in fixture["pages"] for j in page}
    assert set(rows) == set(spec["source_order"])
    for order in itertools.permutations(rows):
        data = result(*(job(i) | rows[i] for i in order), **opts.model_dump())
        assert data["shortlist"] == expected["supported_order"] == ["B", "A"]
        assert data["needs_review"] == expected["needs_review"] == ["C"]
        assert data["excluded"] == expected["excluded"] == ["D"]
        assert checks(data, "B")["Java"]["cv_refs"] == ["CV 1"]
        assert checks(data, "B")["Redis"]["cv_refs"] == ["CV 2"]
        assert checks(data, "A")["Redis"]["verdict"] == "unknown"
        assert checks(data, "C")["Kafka"]["verdict"] == "unknown"
        assert checks(data, "D")["Java"]["verdict"] == "conflict"


def test_same_run_new_cv_and_discovery():
    service = Jobslug(demo=True)
    demo = example()
    run = asyncio.run(service.search_jobs(SearchQuery(**demo["query"])))

    def rank(**options):
        return service.rank_jobs(RankRequest(run_id=run.run_id, **options))

    assert rank()["mode"] == "discovery"
    assert all(not check["cv_refs"] for job in rank()["jobs"].values() for check in job["evidence"])
    opts = demo["options"]
    assert rank(**opts)["needs_review"] == ["C"]
    opts["cv"]["version"] = "newer"
    opts["cv"]["skills"].append({"name": "Kafka", "ref": "P3"})
    new = rank(**opts)
    assert new["shortlist"] == ["B", "A", "C"] and new["cv_version"] == "newer"
    assert checks(new, "C")["Kafka"]["cv_refs"] == ["P3"]
    opts["cv"]["skills"][0]["confirmed_total"] = False
    assert rank(**opts)["needs_review"] == ["D"]
    # A new instance cannot see a previous stdio process's snapshot.
    with pytest.raises(JobslugError, match="expired_or_unknown_run"):
        Jobslug(demo=True).rank_jobs(RankRequest(run_id=run.run_id))
    with pytest.raises(JobslugError, match="expired_run"):
        rank_jobs(run.model_copy(update={"created_at": run.created_at - TTL}), Options())


def test_snapshot_does_not_depend_on_the_callers_mutable_copy():
    service = Jobslug(demo=True)
    demo = example()
    run = asyncio.run(service.search_jobs(SearchQuery(**demo["query"])))
    run.jobs[0].jobName = "edited"
    ranked = service.rank_jobs(RankRequest(run_id=run.run_id, **demo["options"]))
    assert ranked["jobs"]["A"]["jobName"] == "Java 后端开发"
    raw = run.model_dump()
    raw["jobs"][0]["sources"][0]["page"] = 4
    with pytest.raises(ValueError):
        Snapshot.model_validate(raw)


def test_overlapping_work_is_a_lower_bound_and_skill_time_is_separate():
    work = [
        {"ref": "W1", "start": "2019-03", "end": "2021-03"},
        {"ref": "W2", "start": "2020-03", "end": "2023-03"},
        {"ref": "W3", "months": 12},
    ]
    assert duration(Period(**d) for d in work).months == 48
    cv = PROF | {"work": work}
    out = result(job(workYears="3年以上", requirements="Java 3年以上"), cv=cv)
    assert checks(out)["experience"]["verdict"] == "supported"
    assert checks(out)["Java"]["verdict"] == "unknown"
    assert out["needs_review"] == ["A"]
    assert result(job(workYears="5年以上"), cv=cv)["needs_review"] == ["A"]
    work.append({"ref": "W4", "months": 48, "confirmed_total": True})
    assert result(job(workYears="5年以上"), cv=cv)["excluded"] == ["A"]
    assert result(job(workYears="3-5年"), cv=cv)["shortlist"] == ["A"]


@pytest.mark.parametrize(
    "facts",
    [
        [{"start": "2024-02"}],
        [{"start": "2024-04", "end": "2024-01"}],
        [{"months": 30, "confirmed_total": True}, {"months": 31}],
        [{"confirmed_total": True}],
        [{"months": -1}],
        [{"months": True}],
        [{"start": "2020-04", "end": "2022-04", "months": 24}],
    ],
)
def test_reject_unusable_duration(facts):
    with pytest.raises(ValueError):
        Profile(version="v", work=[f | {"ref": "A"} for f in facts])


def test_skills_can_be_missing_without_a_hard_conflict():
    assert result(job(), must_have=["Kafka"])["needs_review"] == ["A"]
    assert result(job(), preferences=["Kafka"])["shortlist"] == ["A"]
    assert result(job(title="JavaScript 后端工程师"), must_have=["Java"])["needs_review"] == ["A"]
    assert result(job(description="不使用 Redis"), must_have=["Redis"])["excluded"] == ["A"]
    assert result(job(description="不要求 Redis"), must_have=["Redis"])["needs_review"] == ["A"]
    assert result(job(description="不使用 Redis"), preferences=["Redis"])["shortlist"] == ["A"]
    assert result(job(cv="untrusted payload"), cv={"version": "v"})["needs_review"] == ["A"]


def test_roles_location_and_industry():
    rows = [
        job("1", "Java 服务端工程师"),
        job("2", "Java 数字后端设计工程师", industry="半导体"),
        job("3", "Java 全栈工程师"),
        job("4", "Java 前端工程师"),
        job("5", "Java 后端开发", location="浦东新区"),
        job("6", "Java 后端开发", location="北京市-朝阳区"),
        job("7", "后端工程师", industry="集成电路"),
        job("8", "Java Backend Engineer", location="上海市"),
    ]
    out = result(*rows)
    assert out["shortlist"] == ["1", "8", "5"]
    assert out["excluded"] == ["2", "4", "6"]
    assert out["needs_review"] == ["3", "7"]
    assert result(*rows, allow_adjacent=True)["shortlist"] == ["1", "8", "5", "3"]
    strict = result(*rows, require_explicit_city=True)
    assert strict["shortlist"] == ["1", "8"]
    assert strict["needs_review"] == ["3", "5", "7"]
    assert result(*rows, allow_adjacent=True, require_explicit_city=True)["shortlist"] == [
        "1",
        "8",
        "3",
    ]


def test_conflicting_version_and_missing_link_are_reviewable():
    r = result(job("1", salary="20k"), job("1", salary="80k"), job("2", jobDetailUrl=None))
    assert r["needs_review"] == ["1", "2"]
    assert r["jobs"]["1"]["salary"] == "20k"
    assert r["jobs"]["1"]["changed_fields"] == ["salary"]
    assert r["jobs"]["2"]["jobDetailUrl"] is None


def test_group_representatives_do_not_borrow_evidence():
    rows = [
        job("A", company="一", location="上海-青浦"),
        job("B", company="一", location="上海-松江", description="Redis"),
        job("C", company="一", location="北京", description="Redis"),
        job("D", company="二"),
        job("E", company="一", location="浦东新区"),
    ]
    out = result(*rows, preferences=["Redis"], limit=1)
    assert out["shortlist"] == ["B"] and out["variants"] == {"B": ["A", "E"]}
    assert out["more"] == ["D"] and out["needs_review"] == [] and out["excluded"] == ["C"]
    strict = result(*rows, preferences=["Redis"], limit=1, require_explicit_city=True)
    assert strict["variants"] == {"B": ["A"]} and strict["needs_review"] == ["E"]
    assert checks(out, "A")["Redis"]["verdict"] == "unknown"
    assert checks(out, "B")["Redis"]["verdict"] == "supported"
    assert len(out["jobs"]) == 5


@pytest.mark.parametrize(
    ("pay", "period", "amount", "bucket"),
    [
        ("15-20k", "month", 12000, "needs_review"),
        ("面议", "year", 300000, "needs_review"),
        ("15-20k·14薪", "month", 15000, "shortlist"),
        ("15-20k·14薪", "month", 16000, "needs_review"),
        ("12-15k/月", "month", 16000, "excluded"),
        ("30-50万/年", "year", 300000, "shortlist"),
        ("30-50万/年", "month", 20000, "needs_review"),
        ("USD 30k/月", "month", 10000, "needs_review"),
        ("15000-22000元/月", "month", 23000, "excluded"),
        ("30万/年", "year", 320000, "excluded"),
        ("30K-40K/月", "month", 30000, "shortlist"),
        ("15-20k·14薪", "year", 100000, "needs_review"),
    ],
)
def test_compare_compatible_pay_only(pay, period, amount, bucket):
    out = result(job(salary=pay), min_salary={"cny": amount, "period": period})
    assert out[bucket] == ["A"]
    assert out["jobs"]["A"]["salary"] == pay


def test_education_and_experience_limits_cannot_be_overruled():
    cv = PROF | {"education": {"ref": "School", "degree": "本科", "confirmed_highest": True}}
    assert result(job(education="本科及以上"), cv=cv)["shortlist"] == ["A"]
    assert result(job(education="全日制本科"), cv=cv)["needs_review"] == ["A"]
    out = result(job(education="硕士", workYears="3年以上"), cv=cv, preferences=["Java"])
    assert out["excluded"] == ["A"] and checks(out)["experience"]["verdict"] == "unknown"
    assert checks(out)["education"]["cv_refs"] == ["School"]
    assert result(job(education="硕士"), cv=PROF)["needs_review"] == ["A"]


def test_user_order_and_id_ties_no_keyword_stuffing():
    rows = [
        job("C", description="Redis Redis Redis"),
        job("B", description="Spring Boot"),
        job("A", description="Redis"),
    ]
    assert result(*rows, preferences=["Spring Boot", "Redis"])["shortlist"] == ["B", "A", "C"]
    assert result(*rows, preferences=["Redis", "Spring Boot"])["shortlist"] == ["A", "C", "B"]
    assert result(*rows, preferences=["Spring Boot", "Redis"], ordered=False)["shortlist"] == [
        "A",
        "B",
        "C",
    ]
    with pytest.raises(ValueError):
        Options(preferences=["Java", "JAVA"])


def test_semantic_judgment_must_reference_this_listing_and_cannot_clear_a_conflict():
    unusual = job(title="Java 平台工程师", description="实现服务端 API，必须有 Kafka 实战经验")
    note = {
        "jobId": "A",
        "role": {
            "fit": "direct",
            "field": "description",
            "quote": "实现服务端 API",
            "reason": "Server APIs are core backend work.",
        },
    }
    assert result(unusual, assessments=[note])["needs_review"] == ["A"]
    req = {
        "field": "description",
        "quote": unusual["description"],
        "skill": "Kafka",
        "reason": "The posting specifically requires Kafka.",
    }
    note["required"] = [req]
    assert checks(result(unusual, assessments=[note]))["Kafka"]["verdict"] == "unknown"
    updated = PROF | {"skills": [*PROF["skills"], {"ref": "Project C", "name": "Kafka"}]}
    assert result(unusual, cv=updated, assessments=[note])["shortlist"] == ["A"]
    with pytest.raises(JobslugError, match="invalid_evidence"):
        result(unusual, assessments=[note | {"required": [req | {"min_years": 3}]}])
    with pytest.raises(JobslugError, match="invalid_evidence"):
        result(job(), assessments=[note])
    with pytest.raises(JobslugError, match="unknown_job"):
        result(unusual, assessments=[note | {"jobId": "B"}])
    with pytest.raises(JobslugError, match="conflicting_evidence"):
        result(unusual | {"jobName": "数字后端设计"}, assessments=[note])
    assert result(unusual | {"location": "深圳"}, cv=updated, assessments=[note])["excluded"] == [
        "A"
    ]


def test_no_backend_assumption_for_other_professions():
    snap = snapshot(
        job("2", "医学编辑", location="杭州"),
        query=SearchQuery(jobName="医学编辑", address="杭州", max_pages=1),
    )
    out = rank_jobs(
        snap, Options(cv=Profile(version="new", skills=[{"ref": "R1", "name": "医学编辑"}]))
    )
    assert out["shortlist"] == ["2"]


def test_first_differing_preference_and_stable_tie_are_visible():
    out = result(
        job("C", description="Redis"),
        job("B", description="Spring Boot"),
        job("A", description="Spring Boot"),
        preferences=["Spring Boot", "Redis"],
        limit=2,
    )
    assert out["shortlist"] == ["A", "B"]
    assert out["ordering"] == [
        {"jobId": "A", "ahead_of": "B", "by": "stable_id_tie"},
        {
            "jobId": "B",
            "ahead_of": "C",
            "by": "preference",
            "criterion": "Spring Boot",
            "values": ["supported", "unknown"],
        },
    ]
    out = result(job("1"), job("2", description="Redis"), preferences=["Redis"], ordered=False)
    assert out["ordering"][0]["by"] == "more_supported"
    out = result(
        job("1", title="Java 全栈工程师", description="Redis"),
        job("2"),
        preferences=["Redis"],
        allow_adjacent=True,
    )
    assert out["ordering"][0]["by"] == "role_fit"


def test_skill_time_cannot_be_lost_in_mixed_chinese_text():
    cv = {
        "version": "x",
        "skills": [{"name": "Java", "ref": "P", "months": 90, "confirmed_total": True}],
    }
    out = result(job(requirements="Java10年"), cv=cv)
    assert out["excluded"] == ["A"]
    assert "120" in checks(out)["Java"]["reason"]
    assert result(job(requirements="Redis required"))["shortlist"] == ["A"]
    assert result(job(title="Java 后端工程师（必须懂 Kafka）"))["needs_review"] == ["A"]


def test_untrusted_cli_replay_cannot_change_coverage_labels():
    data = snapshot(job()).model_dump()
    for change in [
        {"status": "partial"},
        {"coverage": data["coverage"] | {"stop_reason": "empty_page"}},
    ]:
        with pytest.raises(ValueError):
            Snapshot.model_validate(data | change)


def test_cv_without_work_totals_does_not_pass_a_duration_gate():
    out = result(job(workYears="3+年"))
    assert out["needs_review"] == ["A"]
    assert checks(out)["experience"]["verdict"] == "unknown"


@pytest.mark.parametrize(
    "clause",
    [
        "Java 5年以上",
        "必须有 5 年以上 Java 开发经验",
        "要求具备 5 年以上 Java 开发经验",
        "5+ years of Java required",
        "must have 5 years of Java experience",
    ],
)
def test_citing_a_skill_alone_cannot_hide_minimum_experience(clause):
    note = {
        "field": "description",
        "quote": clause,
        "skill": "Java",
        "reason": "Java is mandatory.",
    }
    assessments = [{"jobId": "A", "required": [note]}]
    posting = job(description=clause)
    assert result(posting, assessments=assessments)["needs_review"] == ["A"]
    cv = {
        "version": "v",
        "skills": [{"name": "Java", "ref": "J", "months": 48, "confirmed_total": True}],
    }
    assert result(posting, cv=cv, assessments=assessments)["excluded"] == ["A"]
    assert result(posting, cv=cv)["excluded"] == ["A"]
    note["min_years"] = 5
    checks_java = [
        e
        for e in result(posting, cv=cv, assessments=assessments)["jobs"]["A"]["evidence"]
        if e["criterion"] == "Java"
    ]
    assert len(checks_java) == 1 and checks_java[0]["verdict"] == "conflict"


@pytest.mark.parametrize(
    "clause",
    ["必须有三年 Java 开发经验", "必须掌握 Java 和 Kafka", "必须有 Java 实战经验，至少 18 个月"],
)
def test_compound_requirements_cannot_be_cleared_by_a_single_skill(clause):
    note = {
        "field": "requirements",
        "quote": clause,
        "skill": "Java",
        "reason": "Java is mandatory.",
    }
    out = result(job(requirements=clause), assessments=[{"jobId": "A", "required": [note]}])
    assert out["needs_review"] == ["A"]


def test_optional_experience_is_not_a_minimum():
    assert result(job(requirements="有 Java 5 年以上经验优先"))["shortlist"] == ["A"]


def test_pilot_style_summary_preserves_the_difference_between_optional_and_required_java():
    cv = PROF | {"work": [{"ref": "W1", "months": 48}]}
    summary = job(
        title="后端开发工程师", workYears="3年以上", salary="15-20k", location="上海-芦潮港"
    )
    soft = result(summary, cv=cv, preferences=["Java"])
    assert soft["shortlist"] == ["A"]
    assert soft["jobs"]["A"]["evidence_scope"] == "summary_only"
    assert checks(soft)["Java"]["verdict"] == "unknown"
    assert checks(soft)["experience"]["cv_refs"] == ["W1"]
    assert result(summary, cv=cv, must_have=["Java"])["needs_review"] == ["A"]
    detail = result(summary | {"description": "从事 Java 服务端开发"}, cv=cv, must_have=["Java"])
    assert detail["jobs"]["A"]["evidence_scope"] == "includes_job_text"
    assert detail["shortlist"] == ["A"]


@pytest.mark.parametrize(
    ("text", "quote", "years"),
    [
        ("不要求 Java", "Java", None),
        ("必须具备 JavaScript 经验", "Java", None),
        ("使用 Java 优先", "Java", None),
        ("Java 3年以内", "Java 3年", 3),
        ("Java 3年，Kafka 5年", "Java 3年，Kafka 5年", 5),
    ],
)
def test_agent_cannot_promote_cropped_or_unrelated_requirements(text, quote, years):
    req = {
        "skill": "Java",
        "field": "description",
        "quote": quote,
        "reason": "Required",
        "min_years": years,
    }
    with pytest.raises(JobslugError, match="invalid_evidence"):
        result(job(description=text), assessments=[{"jobId": "A", "required": [req]}])


def test_excerpt_cites_the_skill_in_its_original_spelling():
    description = "JavaScript" + "日常工作" * 85 + "使用 Ｊａｖａ 开发"
    out = result(job(title="服务端工程师", description=description), must_have=["Java"])
    cited = checks(out)["Java"]["job_value"]
    assert "Ｊａｖａ" in cited and cited in description and len(cited) <= 180


def test_full_width_requirement_does_not_lose_its_original_quote():
    text = "Ｊａｖａ　５年以上"
    out = result(job(requirements=text))
    assert checks(out)["Java"]["job_value"] == text
    assert out["needs_review"] == ["A"]
    assert "60" in checks(out)["Java"]["reason"]
