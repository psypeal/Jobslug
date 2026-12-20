"""One fictional shortlist, four CVs and a local detail review. No web requests."""

import asyncio
import json

from jobslug.contracts import SearchQuery
from jobslug.liepin import PageData
from jobslug.profile import Options
from jobslug.ranking import rank_jobs
from jobslug.search import collect

from .cv_compare import profiles


def example():
    # Opaque, non-live placeholders. Never navigate to fixture links.
    rows = [
        {
            "jobId": "A",
            "company": "演示工坊",
            "jobName": "后端研发",
            "jobDetailUrl": "https://www.liepin.com/job/fiction-workshop.shtml",
            "location": "上海-张江",
            "workYears": "3年以上",
            "education": "本科",
        },
        {
            "jobId": "B",
            "company": "演示量研",
            "jobName": "量化平台服务端研发",
            "jobDetailUrl": "https://www.liepin.com/job/fiction-research.shtml",
            "location": "上海",
            "workYears": "3-5年",
            "education": "本科",
        },
        {
            "jobId": "C",
            "company": "演示视图",
            "jobName": "Java 后端工程师",
            "jobDetailUrl": "https://www.liepin.com/job/fiction-charts.shtml",
            "location": "上海",
            "workYears": "经验不限",
            "education": "本科",
        },
    ]
    text = [
        (
            "技术方向：Java。负责用 Java 开发生产排程模块。",
            "1、熟悉 Spring Boot、Redis。2、具备接口测试能力。",
        ),
        (
            "设计量化平台的后端架构，维护行情微服务。",
            "1. 至少3年后端开发经验，精通 Python，有因子研究经验优先。",
        ),
        (
            "负责报表前端架构设计。与后端团队协作。",
            "1. 1年以上相关工作经验。2. 精通 JavaScript。3. Java 经验优先。",
        ),
    ]
    observations = [
        {name: row[name] for name in ("jobId", "jobName", "company", "jobDetailUrl")}
        | {
            "location": "上海-浦东新区",
            "status": "transient",
            "next_heading": "其他信息",
            "description": duties,
            "requirements": conditions,
        }
        for row, (duties, conditions) in zip(rows, text, strict=True)
    ]
    return rows, observations


async def snapshot(rows):
    async def read(query, page):
        return PageData(rows, "0")

    return await collect(
        SearchQuery(jobName="后端开发", address="上海", max_pages=1), read, source="demo"
    )


def compare():
    rows, observations = example()
    pool = asyncio.run(snapshot(rows))
    results = {}
    for name, options in profiles().items():
        if not options.cv:
            continue
        summary = rank_jobs(pool, options)
        detail = rank_jobs(pool, Options(cv=options.cv, details=observations))
        results[name] = {
            "summary_shortlist": summary["shortlist"],
            "detail_shortlist": detail["shortlist"],
            "review_order": [group[0] for group in detail["review_groups"]],
            "decisive_checks": [item["by"] for item in detail["review_ordering"]],
            "excluded": detail["excluded"],
        }
    return results


if __name__ == "__main__":
    print(json.dumps({"source": "fictional", "cases": compare()}, indent=2))
