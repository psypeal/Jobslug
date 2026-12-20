<div align="center">

# ![Jobslug](docs/assets/jobslug.svg)

</div>

<details name="jobslug-language" lang="zh-CN">
<summary align="center"><strong>用 AI 助手在猎聘找工作</strong></summary>

<div align="center" id="user-content-chinese">

[English](#user-content-english) &nbsp; / &nbsp; **简体中文**

[接入助手](docs/setup.zh-CN.md) &nbsp; · &nbsp; [匹配规则](docs/agent-workflow.zh-CN.md) &nbsp; · &nbsp; [v0.1.0](https://github.com/psypeal/Jobslug/releases/tag/v0.1.0)

</div>

## 一次搜索，四个岗位

> 我有四年 Java 开发经验。帮我找上海的后端岗位，优先考虑用 Spring Boot 和 Redis 的团队，也列出还需要确认的条件。

示例中有两页虚构职位，共 5 条。Jobslug 去重后，将 4 个岗位逐一与简历比对。

| 结&nbsp;果 | 岗位与判断依据 |
| :---: | :--- |
| **首选** | **B · 服务端工程师**用到了 Spring Boot 和 Redis，两项都匹配。 |
| **次选** | **A · Java 后端开发**提到了 Spring Boot，是否使用 Redis 还不清楚。 |
| **复核** | **C · Java 后端工程师**要求 Kafka，简历中未提及相关经验。 |
| **排除** | **D · 高级后端工程师**要求至少五年 Java 经验，你有四年。 |

<details>
<summary><strong>在终端运行示例</strong> · 无需猎聘账号</summary>

准备好 [uv](https://docs.astral.sh/uv/)、Git 和 Python 3.11 或更高版本。此命令需要联网加载 Jobslug。示例使用虚构的简历和职位，不访问猎聘。

```sh
uvx --from git+https://github.com/psypeal/Jobslug@v0.1.0 jobslug demo --summary
```

如需离线运行示例，可先[安装 wheel 包](docs/setup.zh-CN.md#命令行)。

</details>

## 用自己的简历匹配

[配置本地 MCP 服务](docs/setup.zh-CN.md)，在 AI 助手中选择简历，告诉它目标岗位和城市。Jobslug 通过[猎聘官方 MCP](https://github.com/liepin-tech-2026/liepin-job-mcp) 搜索职位，在本地匹配和排序。换一份简历，也能对同一批岗位重新排序。

**只读搜索。** Jobslug 不向猎聘发送简历，不投递，也不联系招聘方。搜索真实职位需要本人授权。部分岗位仅提供摘要，完整要求仍需核实。

[隐私](docs/setup.zh-CN.md#隐私与授权) · [助手技能](src/jobslug/skills/jobslug/SKILL.md) · [命令行](docs/setup.zh-CN.md#命令行) · [参与贡献](CONTRIBUTING.md) · [MIT](LICENSE)

</details>

<details name="jobslug-language" lang="en" open>
<summary align="center"><strong>Search Liepin with your AI agent</strong></summary>

<div align="center" id="user-content-english">

**English** &nbsp; / &nbsp; [简体中文](#user-content-chinese)

[Agent setup](docs/setup.md) &nbsp; · &nbsp; [Ranking](docs/agent-workflow.md) &nbsp; · &nbsp; [v0.1.0](https://github.com/psypeal/Jobslug/releases/tag/v0.1.0)

</div>

## One search, four jobs

> Find backend jobs in Shanghai that fit my four years of Java experience. Prioritize Spring Boot and Redis. What do I need to confirm?

The demo has five listings across two pages. Jobslug removes one duplicate and checks four jobs against a fictional CV.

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

</details>
