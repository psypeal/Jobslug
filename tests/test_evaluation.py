"""Guard the evaluation method and keep known failure cases visible."""

import asyncio

from benchmarks.evaluate import dcg, evaluate, representatives


def test_a_representative_never_gets_a_siblings_grade():
    groups = [["weak", "strong"], ["solo"]]
    grades = {"weak": 0, "strong": 3, "solo": 1}
    selected = representatives(["weak", "strong", "solo"], groups)
    assert selected == ["weak", "solo"]
    assert dcg(selected, grades) < 1
    assert dcg(["strong", "solo"], grades) > 7
    assert dcg(["solo"] * 5 + ["strong"], grades) == dcg(["solo"] * 5, grades)


def test_synthetic_order_and_abstentions():
    report = asyncio.run(evaluate())
    assert report["scored_queries"] == 4
    assert report["no_gain_queries"] == report["correct_abstentions"] == 1
    assert report["unsupported_in_shortlist"] == 0
    cases = {row["case"]: row for row in report["cases"]}
    assert cases["Title ambiguity and variants"]["orders"]["jobslug"] == ["6", "7"]
    assert cases["No supported role"]["ndcg_at_5"]["jobslug"] is None
    # Core service development now corroborates the first role. The two
    # other eligible summaries still tie despite different reviewer grades.
    thin = cases["Thin summaries and a genuine tie"]
    assert thin["orders"]["jobslug"] == ["36", "31", "34"]
    assert thin["ndcg_at_5"]["jobslug"] < 1
    for row in cases.values():
        assert all(x is None or 0 <= x <= 1 for x in row["ndcg_at_5"].values())


def test_district_inference_differences_against_the_original_labels_remain_visible():
    report = asyncio.run(evaluate(require_explicit_city=False))
    assert [i for c in report["cases"] for i in c["unsupported_in_shortlist"]] == ["3", "33"]
