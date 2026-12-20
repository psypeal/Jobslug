"""Jobslug's JSON interface. Read private facts only from stdin."""

import argparse
import asyncio
import getpass
import json
import os
import sys
import warnings
from importlib.resources import files
from typing import Any, NoReturn

from . import __version__
from .contracts import JobslugError, SearchQuery, read_json
from .liepin import check_schema
from .ranking import rank_jobs
from .service import Jobslug, LocalRank, Pipeline, example


class Parser(argparse.ArgumentParser):
    def error(self, message: str) -> NoReturn:
        # Unknown flags may themselves be secrets.
        raise JobslugError("invalid_arguments")


def parser() -> argparse.ArgumentParser:
    root = Parser(
        prog="jobslug",
        description="Read-only Liepin search and local CV matching.",
        allow_abbrev=False,
    )
    root.add_argument("--version", action="version", version=__version__)
    cmds = root.add_subparsers(dest="action", required=True)
    demo = cmds.add_parser("demo", help="Run the fictional Shanghai example offline.")
    view = demo.add_mutually_exclusive_group()
    view.add_argument("--input", action="store_true", help="Print the fictional request as JSON.")
    view.add_argument("--summary", action="store_true", help="Print a human-readable explanation.")
    search = cmds.add_parser("search", help="Return a validated search snapshot.")
    search.add_argument("--role", required=True)
    search.add_argument("--city", required=True)
    search.add_argument("--max-pages", type=int, default=2)
    search.add_argument(
        "--counts-only", action="store_true", help="Return coverage without job data or a run ID."
    )
    find = cmds.add_parser("find", help="Read {query, options} from stdin and search then rank.")
    server = cmds.add_parser("serve", help="Start the local stdio MCP server.")
    for command in (search, find, server):
        command.allow_abbrev = False
        group = command.add_mutually_exclusive_group()
        group.add_argument(
            "--demo", action="store_true", help="Use only the bundled fictional Shanghai listings."
        )
        if command != server:
            group.add_argument(
                "--prompt-token",
                action="store_true",
                help="Request a one-time credential on the controlling terminal.",
            )
    cmds.add_parser(
        "rank",
        help="Read {snapshot, options} from stdin, including any authorized detail observations. No network.",
    )
    cmds.add_parser(
        "check", help="Check Liepin's public MCP search schema without credentials or searches."
    )
    cmds.add_parser("skill-path", help="Print the path to the bundled agent skill.")
    return root


def _credential(args: argparse.Namespace) -> str | None:
    if args.demo:
        return None
    if getattr(args, "prompt_token", False):
        with warnings.catch_warnings():
            warnings.simplefilter("error", getpass.GetPassWarning)
            try:
                return getpass.getpass("Liepin MCP token (hidden, this run only) > ").strip()
            except (getpass.GetPassWarning, EOFError, OSError):
                raise JobslugError("private_terminal_required") from None
    return os.environ.get("LIEPIN_MCP_TOKEN") or None


def _read() -> Any:
    if sys.stdin.isatty():
        raise JobslugError("stdin_json_required")
    raw = sys.stdin.buffer.read(12_000_001)
    if len(raw) > 12_000_000:
        raise JobslugError("input_too_large")
    return read_json(raw)


def _summary(output: dict[str, Any]) -> str:
    lines = [
        "Jobslug  /  Fictional example  /  上海 · 后端开发",
        f"{output['coverage']['rows']} rows · {output['coverage']['distinct_ids']} distinct jobs · offline",
    ]
    labels = [(key, f"#{i}") for i, key in enumerate(output["shortlist"], 1)]
    labels.extend((key, "Review") for key in output["needs_review"])
    labels.extend((key, "Exclude") for key in output["excluded"])
    for key, label in labels:
        job = output["jobs"][key]
        lines.append(f"\n{label}  {key}  {job['jobName']}")
        for e in job["evidence"]:
            if e["criterion"] in {"role", "location"} or (
                label in {"Review", "Exclude"}
                and (e["verdict"] == "supported" or e["kind"] == "preference")
            ):
                continue
            refs = ", ".join(e["cv_refs"]) or "no citation"
            lines.append(f"  {e['criterion']} · {e['verdict']} · {refs} · {e['reason']}")
    return "\n".join(lines)


async def _run(args: argparse.Namespace) -> dict[str, Any] | str | None:
    if args.action == "check":
        return await check_schema()
    if args.action == "skill-path":
        return str(files("jobslug").joinpath("skills/jobslug"))
    if args.action == "demo":
        raw = example()
        raw.pop("pages")
        if args.input:
            return raw
        result = await Jobslug(demo=True).find(Pipeline.model_validate(raw))
        return _summary(result) if args.summary else result
    if args.action == "rank":
        local = LocalRank.model_validate(_read())
        return rank_jobs(local.snapshot, local.options)
    if args.action == "serve":
        from .mcp_server import serve

        await serve(_credential(args), demo=args.demo)
        return None
    if args.action == "search":
        query = SearchQuery(jobName=args.role, address=args.city, max_pages=args.max_pages)
        service = Jobslug(_credential(args), demo=args.demo)
        snapshot = await service.search_jobs(query)
        fields = {"source", "status", "coverage"} if args.counts_only else None
        return snapshot.model_dump(mode="json", include=fields)
    pipeline = Pipeline.model_validate(_read())
    return await Jobslug(_credential(args), demo=args.demo).find(pipeline)


def main() -> int:
    try:
        output = asyncio.run(_run(parser().parse_args()))
        if output is None:
            return 0
        if isinstance(output, str):
            print(output)
        else:
            sys.stdout.buffer.write(
                (json.dumps(output, ensure_ascii=False, separators=(",", ":")) + "\n").encode(
                    "utf-8"
                )
            )
        return 0
    except JobslugError as e:
        error = e.public()
    except (ValueError, RecursionError):
        error = JobslugError("invalid_request").public()
    except KeyboardInterrupt:
        return 130
    except Exception:
        error = JobslugError("internal_error").public()
    print(json.dumps(error), file=sys.stderr)
    return 2
