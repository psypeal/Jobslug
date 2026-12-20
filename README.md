<div align="center">

**English** &nbsp; / &nbsp; [简体中文](README.zh-CN.md)

# ![Jobslug](docs/assets/jobslug.svg)

**Search Liepin with your AI agent. See how each job fits your CV.**

[Agent setup](docs/setup.md) &nbsp; · &nbsp; [Ranking](docs/agent-workflow.md) &nbsp; · &nbsp; [v0.1.0](https://github.com/psypeal/Jobslug/releases/tag/v0.1.0)

</div>

## One search, four jobs

> Find backend jobs in Shanghai that fit my four years of Java experience. Prioritize Spring Boot and Redis. What do I need to confirm?

In this fictional search, Jobslug finds five listings on two pages. One is a duplicate.

| Result | Job and evidence |
| :---: | :--- |
| **1st** | **B · Backend engineer** matches both Spring Boot and Redis. |
| **2nd** | **A · Java backend developer** lists Spring Boot. Redis is unconfirmed. |
| **Review** | **C · Java backend engineer** requires Kafka. Your CV doesn’t mention it. |
| **Excluded** | **D · Senior backend engineer** requires five years of Java. You have four. |

<details>
<summary><strong>Try the demo without an account</strong></summary>

Use [uv](https://docs.astral.sh/uv/), Git and Python 3.11+. This command needs network access to load Jobslug. The demo uses fictional data and never contacts Liepin. It prints the original Chinese job titles.

```sh
uvx --from git+https://github.com/psypeal/Jobslug@v0.1.0 jobslug demo --summary
```

To run offline after installation, [install the wheel](docs/setup.md#command-line).

</details>

## Use your own CV

[Connect your agent](docs/setup.md), select your CV and specify a role and city. Jobslug searches via [Liepin’s official MCP](https://github.com/liepin-tech-2026/liepin-job-mcp) and ranks locally. You can compare CVs without another search.

**Read-only.** Jobslug never sends your CV to Liepin, applies for jobs or contacts recruiters. Live search requires your own authorization. Some listings include only a summary.

[Privacy](PRIVACY.md) · [Skill](src/jobslug/skills/jobslug/SKILL.md) · [CLI](docs/setup.md#command-line) · [Contribute](CONTRIBUTING.md) · [MIT](LICENSE)
