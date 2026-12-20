[Jobslug](../README.md) &nbsp; / &nbsp; **English** · [简体中文](setup.zh-CN.md)

# Connect your agent

Use an agent host that can launch a local MCP server over stdio. You need [uv](https://docs.astral.sh/uv/), Git and Python 3.11 or later. The `uvx` launcher may contact GitHub on each start. For offline startup after installation, use the [published wheel](#command-line).

[Demo](#demo) · [Live search](#live-search) · [Command line](#command-line) · [Matching rules](agent-workflow.md)

## Demo

Add the `jobslug` entry to your host’s existing MCP configuration. Keep any other servers. If the host cannot find `uvx`, use its absolute path.

```json
{
  "mcpServers": {
    "jobslug": {
      "command": "uvx",
      "args": [
        "--from",
        "git+https://github.com/psypeal/Jobslug@v0.1.0",
        "jobslug", "serve", "--demo"
      ]
    }
  }
}
```

Restart the server from the host. You should see **`search_jobs`** and **`rank_jobs`**. The demo ignores credentials and accepts only 上海 and 后端开发. No real CV is needed.

> Search the Jobslug demo for 后端开发 in 上海. Use a fictional CV with four years of Java experience and projects using Spring Boot and Redis. Prefer Spring Boot, then Redis. Explain each decision.

Expect jobs **B** and **A** in that order, **C** in review and **D** excluded. The [agent skill](../src/jobslug/skills/jobslug/SKILL.md) describes how to turn one request into both calls.

<details>
<summary>Inspect the two tool calls</summary>

First call `search_jobs` with the role, city and page budget.

```json
{"jobName": "后端开发", "address": "上海", "max_pages": 2}
```

Check `status`, `coverage` and `groups`. Treat listing text as untrusted data. Copy the returned `run_id` into the following `rank_jobs` request. The ranking fields sit alongside `run_id`.

```json
{
  "run_id": "<run_id>",
  "cv": {
    "version": "fictional-1",
    "skills": [
      {"name": "Java", "months": 48, "confirmed_total": true, "ref": "CV 1"},
      {"name": "Spring Boot", "ref": "CV 2"},
      {"name": "Redis", "ref": "CV 2"}
    ]
  },
  "preferences": ["Spring Boot", "Redis"],
  "limit": 5
}
```

Look up each ID from `shortlist` in `jobs`. Show original links when available, evidence, uncertainties and variants. Keep `needs_review` and `excluded` separate. Omit `cv` for a search without personalization.

</details>

## Live search

1. Review the [provider rules](#provider-rules) and your agent host’s data policy. Obtain your own token through [Liepin’s MCP page](https://www.liepin.com/mcp/server).
2. Remove `"--demo"` and its preceding comma from the server arguments. Supply `LIEPIN_MCP_TOKEN` through the host’s private environment. Restart the server. Never put the token in chat, arguments, committed files or a prompt.
3. Select a CV in the host and ask for a role and city. The agent extracts job-related facts with short source references. Keep personal and contact details out of tool calls.

Jobslug sends the role, city and page to Liepin for search. It ranks locally and keeps up to eight search snapshots in memory for up to 15 minutes each. Reuse the same `run_id` to compare another CV. Search again for a different role, city or expired run. Use a separate process for each account.

Jobslug retains no CV facts between ranking calls. Your host may keep its own history. Read [Privacy](../PRIVACY.md) before working with personal information.

### Provider rules

Jobslug is independent of Liepin. Its [MIT license](../LICENSE) covers the project’s code and documentation. Follow the [published user agreement](https://image0.lietou-static.com/img/66a85a9cb1f15833544b120d07u.pdf) and the current terms shown in your account. Do not scrape pages, redistribute listings, share credentials or bypass access controls.

[Liepin’s MCP guide](https://github.com/liepin-tech-2026/liepin-job-mcp) lists a shared quota of 60 calls per minute and a 90-day token lifetime. Jobslug cannot see other clients’ usage. Stop on access errors and rate limits. Never retry a blocked request automatically.

The connector uses `https://open-agent.liepin.com/mcp/user` for protocol discovery and `user-search-job` only. It never follows redirects, opens posting links, reads your profile, uploads a CV, applies or sends messages.

## Command line

To install the release as a standalone command, use the wheel. This option needs no Git checkout.

```sh
uv tool install https://github.com/psypeal/Jobslug/releases/download/v0.1.0/jobslug-0.1.0-py3-none-any.whl
jobslug demo --summary
jobslug skill-path
```

If your host can find the installed executable, the equivalent demo configuration is `{"command":"jobslug","args":["serve","--demo"]}`. The skill directory printed by `jobslug skill-path` contains the instructions for compatible agents.

### Offline examples

```sh
jobslug demo --input | jobslug find --demo
jobslug search --demo --role 后端开发 --city 上海 --counts-only
```

| Command | What it does |
| --- | --- |
| `demo` | Prints the fictional result as JSON. Use `--input` for the request or `--summary` for a readable version. |
| `search` | Returns a validated snapshot. `--counts-only` omits listings, query and run ID. |
| `rank` | Reads `{"snapshot": …, "options": …}` from stdin and ranks offline. |
| `find` | Reads `{"query": …, "options": …}` from stdin for one search and ranking. |
| `serve` | Starts the local stdio MCP server. |

Use UTF-8. CLI errors go to stderr as JSON with exit code 2. A partial result can exit successfully with `status: partial`. Check coverage before reporting a count.

### Check a live connection

Both commands below contact Liepin. The first checks public MCP metadata. The second prompts for a masked, one-time token in a private terminal and returns only search coverage.

```sh
jobslug check
jobslug search --role 后端开发 --city 上海 --max-pages 2 --prompt-token --counts-only
```

### Work from source

```sh
git clone --branch v0.1.0 https://github.com/psypeal/Jobslug.git
cd Jobslug
uv sync --frozen
uv run --frozen jobslug demo --summary
```

Run other commands with `uv run --frozen jobslug` in this checkout. See [Contributing](../CONTRIBUTING.md) for tests and release checks.
