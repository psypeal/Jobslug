"""Offline equivalence check for the CLI and an actual MCP subprocess.

Run with the Python interpreter from a Jobslug installation. Uses the installed
entry point and no checkout fixtures, live credentials or remote services.
"""

import asyncio
import json
import os
import subprocess
import sys
import sysconfig
from pathlib import Path

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

EXECUTABLE = Path(sysconfig.get_path("scripts")) / ("jobslug.exe" if os.name == "nt" else "jobslug")
ENV = {k: os.environ[k] for k in ("PATH", "SYSTEMROOT", "WINDIR", "TEMP") if k in os.environ}
ENV["PYTHONUTF8"] = "1"


def cli(*args, request=None):
    result = subprocess.run(
        [str(EXECUTABLE), *args],
        input=json.dumps(request) if request is not None else "",
        encoding="utf-8",
        capture_output=True,
        env=ENV,
        check=True,
        timeout=15,
    )
    if result.stderr:
        raise RuntimeError("Unexpected CLI diagnostics")
    return result.stdout.strip()


def stable(response):
    return {key: value for key, value in response.items() if key != "run_id"}


async def compare():
    skill = Path(cli("skill-path"))
    for filename in ("SKILL.md", "agents/openai.yaml"):
        if not (skill / filename).is_file():
            raise RuntimeError(f"Missing bundled skill file {filename}")
    sample = json.loads(cli("demo", "--input"))
    reference = json.loads(cli("demo"))
    pipeline = json.loads(cli("find", "--demo", request=sample))
    snapshot = json.loads(cli("search", "--demo", "--role", "后端开发", "--city", "上海"))
    replay = json.loads(cli("rank", request={"snapshot": snapshot, "options": sample["options"]}))
    server = StdioServerParameters(command=str(EXECUTABLE), args=["serve", "--demo"], env=ENV)
    async with stdio_client(server) as (reader, writer), ClientSession(reader, writer) as client:
        info = await client.initialize()
        tools = (await client.list_tools()).tools
        if sorted(t.name for t in tools) != ["rank_jobs", "search_jobs"] or not all(
            t.annotations and t.annotations.readOnlyHint and not t.annotations.openWorldHint
            for t in tools
        ):
            raise RuntimeError("Unexpected demo tool surface")
        search = await client.call_tool("search_jobs", sample["query"])
        data = search.structuredContent
        if search.isError or not data or data["source"] != "demo":
            raise RuntimeError("Offline MCP search failed")
        response = await client.call_tool(
            "rank_jobs", {"run_id": data["run_id"], **sample["options"]}
        )
        ranked = response.structuredContent
        if response.isError or not ranked or ranked["run_id"] != data["run_id"]:
            raise RuntimeError("Offline MCP ranking failed")
        if json.loads(response.content[0].text) != ranked:
            raise RuntimeError("The text and structured MCP responses differ")
        if not stable(reference) == stable(pipeline) == stable(replay) == stable(ranked):
            raise RuntimeError("CLI and stdio MCP returned different evidence or results")
        if (ranked["shortlist"], ranked["needs_review"], ranked["excluded"]) != (
            ["B", "A"],
            ["C"],
            ["D"],
        ):
            raise RuntimeError("Unexpected decisions in fictional case")
        if ranked["jobs"]["B"]["cv_alignment"] != {
            "level": "explicit",
            "matches": [
                {
                    "criterion": "Java",
                    "basis": "requirement",
                    "field": "requirements",
                    "cv_refs": ["CV 1"],
                }
            ],
        }:
            raise RuntimeError("Missing CV reference or job requirement")
        # Use the same in-memory run. Dropping the Java fact removes the
        # evidence for every mandatory Java minimum in the fictional pool.
        other = {"cv": {"version": "fictional-switch", "skills": [{"name": "Go", "ref": "P2"}]}}
        changed = await client.call_tool("rank_jobs", {"run_id": data["run_id"], **other})
        after = changed.structuredContent
        if (
            changed.isError
            or not after
            or after["shortlist"]
            or after["needs_review"] != ["A", "B", "C", "D"]
        ):
            raise RuntimeError("Old CV evidence carried into the rerank")
        if stable(after) != stable(
            json.loads(cli("rank", request={"snapshot": snapshot, "options": other}))
        ):
            raise RuntimeError("The reranked CLI and stdio results differ")
        restored = await client.call_tool(
            "rank_jobs", {"run_id": data["run_id"], **sample["options"]}
        )
        if restored.isError or restored.structuredContent != ranked:
            raise RuntimeError("Original ranking changed after a CV switch")
        strict = {"require_details": True}
        detailed = await client.call_tool("rank_jobs", {"run_id": data["run_id"], **strict})
        strict_cli = json.loads(cli("rank", request={"snapshot": snapshot, "options": strict}))
        if (
            detailed.isError
            or not detailed.structuredContent
            or stable(detailed.structuredContent) != stable(strict_cli)
            or not strict_cli["details_required"]
            or strict_cli["needs_review"] != ["C"]
        ):
            raise RuntimeError("The detail requirement differs across interfaces")
        rejected = await client.call_tool(
            "rank_jobs",
            {
                "run_id": data["run_id"],
                "details": [
                    {
                        "jobId": "A",
                        "status": "unavailable",
                        "jobDetailUrl": "https://www.liepin.com/job/fiction-mismatch.shtml",
                    }
                ],
            },
        )
        if (
            not rejected.isError
            or (rejected.structuredContent or {}).get("error") != "detail_mismatch"
        ):
            raise RuntimeError("An unrelated link was accepted")
        print(
            json.dumps(
                {
                    "python": sys.version.split()[0],
                    "jobslug": info.serverInfo.version,
                    "tools": [t.name for t in tools],
                    "source": data["source"],
                    "distinct": data["coverage"]["distinct_ids"],
                    "shortlist": ranked["shortlist"],
                    "review": ranked["needs_review"],
                    "excluded": ranked["excluded"],
                    "cli_mcp_equal": True,
                    "same_run_cv_switch": True,
                    "details_gate_equal": True,
                    "unbound_page_rejected": True,
                    "skill_bundled": True,
                }
            )
        )


if __name__ == "__main__":
    asyncio.run(asyncio.wait_for(compare(), timeout=40))
