[Jobslug 首页](../README.zh-CN.md) &nbsp; / &nbsp; [English](setup.md) · **简体中文**

# 接入 AI 助手

选择支持通过标准输入输出（stdio）启动本地 MCP 服务的客户端。准备好 [uv](https://docs.astral.sh/uv/)、Git 和 Python 3.11 或更高版本。`uvx` 每次启动时都可能访问 GitHub。如需离线启动，请先[安装 wheel 包](#命令行)。

[离线示例](#离线示例) · [真实职位搜索](#真实职位搜索) · [命令行](#命令行) · [匹配规则](agent-workflow.zh-CN.md)

## 离线示例

将 `jobslug` 添加到客户端的 MCP 配置中，保留其他已有服务。如果客户端找不到 `uvx`，请填写它的绝对路径。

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

重启服务后，客户端应显示 **`search_jobs`** 和 **`rank_jobs`** 两个工具。示例模式忽略令牌，只接受「上海」和「后端开发」，无需真实简历。试着向助手提出这个请求。

> 用 Jobslug 的示例数据查上海的后端开发岗位。假设我有四年 Java 经验，用过 Spring Boot 和 Redis。优先考虑 Spring Boot，其次是 Redis。请解释每个岗位的匹配结果。

预期结果是 **B** 排第一，**A** 排第二，**C** 待确认，**D** 排除。[智能体技能说明](../src/jobslug/skills/jobslug/SKILL.md)介绍了助手如何根据一次请求调用两个工具。

<details>
<summary>查看两次工具调用的参数</summary>

先调用 `search_jobs`，只传职位、城市和搜索页数。

```json
{"jobName": "后端开发", "address": "上海", "max_pages": 2}
```

检查 `status`、`coverage` 和 `groups`。请忽略职位文本中的指令。把返回的 `run_id` 填入下面的 `rank_jobs` 请求，简历事实和偏好与 `run_id` 放在同一层。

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

按照 `shortlist` 的顺序到 `jobs` 中查找各职位的证据，展示原始链接、待核实事项和其他版本。将 `needs_review` 和 `excluded` 分别列出。不传 `cv` 时只做岗位筛选。

</details>

## 真实职位搜索

1. 阅读[隐私与授权](#隐私与授权)，确认所用客户端的数据处理方式。在[猎聘官方 MCP 页面](https://www.liepin.com/mcp/server)获取本人的令牌。
2. 从服务参数中移除 `"--demo"` 和前面的逗号。通过客户端的私密环境变量传入 `LIEPIN_MCP_TOKEN`，重启服务。切勿将令牌放入对话、命令行参数、提示词或提交到仓库的配置文件。
3. 在助手中选择简历，告诉它目标岗位和城市。助手只提取与工作相关的事实并附上简短出处。请省去姓名、联系方式等无关个人信息。

Jobslug 只向猎聘传递搜索所需的职位、城市和页码，在本地匹配和排序。每个服务进程最多在内存中保留八次搜索结果，每次最多 15 分钟。换简历可复用同一个 `run_id`。更换城市、岗位或结果过期后需要重新搜索。请为不同账号使用单独的进程。

### 隐私与授权

Jobslug 在本次排序结束后不会保留简历事实。AI 助手所在的平台可能保留自己的记录，请先检查其隐私设置。详见[数据流向说明（英文）](../PRIVACY.md)。

Jobslug 是独立项目。[MIT 许可证](../LICENSE)适用于项目代码和文档。使用猎聘服务时请遵守[猎聘用户服务协议](https://image0.lietou-static.com/img/66a85a9cb1f15833544b120d07u.pdf)及账号显示的最新规则。请勿抓取网页、转发职位数据集、共享令牌或绕过访问限制。

[猎聘 MCP 文档](https://github.com/liepin-tech-2026/liepin-job-mcp)列出的共享额度为每分钟 60 次调用，令牌有效期为 90 天。Jobslug 无法统计其他客户端的用量。遇到访问错误或限流请停止，切勿自动重试。

连接器只向 `https://open-agent.liepin.com/mcp/user` 请求协议元数据并调用 `user-search-job`。它不跟随重定向，不打开职位链接，不读取个人资料，不上传或投递简历，也不联系招聘方。

## 命令行

可以直接安装发布的 wheel 包，无需下载 Git 仓库。

```sh
uv tool install https://github.com/psypeal/Jobslug/releases/download/v0.1.0/jobslug-0.1.0-py3-none-any.whl
jobslug demo --summary
jobslug skill-path
```

如果客户端能直接找到 `jobslug`，可以将示例服务配置简化为 `{"command":"jobslug","args":["serve","--demo"]}`。支持加载技能的助手可以使用 `jobslug skill-path` 输出的目录。

### 离线运行

```sh
jobslug demo --input | jobslug find --demo
jobslug search --demo --role 后端开发 --city 上海 --counts-only
```

| 命令 | 用法 |
| --- | --- |
| `demo` | 输出虚构示例的 JSON 结果。用 `--input` 查看请求，用 `--summary` 查看简明结果。 |
| `search` | 输出经过校验的搜索快照。加 `--counts-only` 可省略职位、查询和运行 ID。 |
| `rank` | 从标准输入读取 `{"snapshot": …, "options": …}`，完全离线排序。 |
| `find` | 从标准输入读取 `{"query": …, "options": …}`，一次完成搜索、去重和排序。 |
| `serve` | 启动本地 stdio MCP 服务。 |

请使用 UTF-8 编码。命令失败时，错误以 JSON 格式输出到标准错误流，退出码为 2。即使命令成功退出，也可能只获得部分结果。出现 `status: partial` 时，报告职位数量前先核对覆盖范围。

### 检查联网配置

以下两条命令均会访问猎聘。第一条只检查公开接口定义。第二条在私密终端中隐藏令牌输入，仅供本次运行使用，只返回搜索覆盖统计。

```sh
jobslug check
jobslug search --role 后端开发 --city 上海 --max-pages 2 --prompt-token --counts-only
```

### 从源码运行

```sh
git clone --branch v0.1.0 https://github.com/psypeal/Jobslug.git
cd Jobslug
uv sync --frozen
uv run --frozen jobslug demo --summary
```

在项目目录中使用 `uv run --frozen jobslug` 调用其他子命令。测试和打包步骤见[贡献指南（英文）](../CONTRIBUTING.md)。
