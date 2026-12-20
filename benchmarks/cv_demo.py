"""Replay a fictional two-page, summary-only search and change CV facts locally."""

import argparse
import asyncio

from jobslug.contracts import SearchQuery
from jobslug.liepin import PageData
from jobslug.ranking import rank_jobs
from jobslug.search import Snapshot, collect

from .cv_compare import profiles


async def fictional_pool() -> Snapshot:
    def row(key, title, company, years, location="上海"):
        return dict(
            jobId=key,
            jobName=title,
            company=company,
            location=location,
            workYears=years,
            education="本科",
        )

    generic = row("A", "后端工程师", "演示一", "3年以上")
    quant = row("B", "量化平台服务端研发", "演示二", "3-5年")
    java = row("C", "Java 后端工程师", "演示三", "经验不限")
    variant = java | {"jobId": "C2", "location": "徐汇区"}
    ambiguous = row("D", "Java 后端研发", "演示四", "经验不限", "普陀区")
    pages = [[generic, variant, quant], [quant, ambiguous, java]]

    async def read(query, number):
        return PageData(pages[number], "0")

    return await collect(
        SearchQuery(jobName="后端开发", address="上海", max_pages=2), read, source="demo"
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--snapshot", action="store_true", help="Emit the fictional snapshot as JSON."
    )
    args = parser.parse_args()
    snapshot = asyncio.run(fictional_pool())
    if args.snapshot:
        print(snapshot.model_dump_json())
        return
    c = snapshot.coverage
    print(
        f"Fictional · 上海 · 后端开发 · {c.rows} rows · {c.distinct_ids} IDs · {c.display_groups} groups"
    )
    for name, options in profiles().items():
        result = rank_jobs(snapshot, options)
        titles = [result["jobs"][k]["jobName"] for k in result["shortlist"]]
        by = result["ordering"][0]["by"] if result["ordering"] else "one group"
        print(f"{name:12}  {' > '.join(titles)}  ({by})")


if __name__ == "__main__":
    main()
