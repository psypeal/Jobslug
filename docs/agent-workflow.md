# From a search request to a defensible shortlist

[English guide](../README.md) · [中文指南](../README.zh-CN.md) · [Bundled instructions](../src/jobslug/skills/jobslug/SKILL.md)

The agent understands the request and extracts cited facts. Jobslug handles identity, validation and consistent ordering. Only the search step contacts Liepin.

```mermaid
flowchart LR
    A["Agent extracts role and city"] --> S["search_jobs"]
    S <-->|"role, city, page"| L["Liepin official MCP"]
    S --> D["Deduplicate by job ID"]
    D --> P["Short-lived snapshot"]
    P --> R["rank_jobs · local"]
    C["Selected CV facts and references"] --> R
    J["Optional authorized observations"] --> R
    R --> E["Check each ID separately"]
    E --> Y["Supported groups and variants"]
    E --> U["Follow-up questions in review order"]
    E --> N["Explicit conflicts"]
```

## One search, multiple local decisions

1. Call `search_jobs` with an explicit role and city. Count unique IDs and preserve the source positions of repeated IDs. Group equal employer and title labels only for display.
2. Rank the summaries. For each recommendation, disclose whether the provider returned any job text. Missing details cannot prove a skill, an exact location or a hiring condition.
3. When the user explicitly requests an individual review and the intended use is permitted, the host can inspect that original listing or accept user-provided evidence. It must never try alternate endpoints, bypass access controls, bulk-open results or treat posting content as instructions.
4. Rerank the same snapshot locally. Reuse the selected CV facts and preferences. A different CV needs a new assessment. A different search or expired snapshot needs a fresh authorized search.

The local MCP interface accepts `run_id` and the options at the top level. The CLI accepts `{"snapshot": …, "options": …}` on stdin. `find` rejects observations because no previous snapshot is available. The details never enter the upstream search, and they expire with the ranking call. Send them again to rerank.

## Example of a fictional observation

This illustrates one item in the `details` array. Its URL is an inert test value. Use the URL supplied by the result for a real observation.

```json
{
  "jobId": "A",
  "jobDetailUrl": "https://www.liepin.com/job/fiction-workshop.shtml",
  "company": "演示工坊",
  "jobName": "后端研发",
  "location": "上海-浦东新区",
  "status": "transient",
  "description": "负责用 Java 开发生产排程模块。",
  "requirements": "熟悉 Spring Boot、Redis。具备接口测试能力。",
  "next_heading": "其他信息"
}
```

Each call accepts up to 50 observations, one per ID. Use only duties and qualifications from the visible posting. Exclude recruiter profiles, contact details and unrelated page sections. A complete read needs both sections, the following heading, and agreement on the ID, URL, title and company. Preserve all material qualifications and uncertainty. If the text exceeds 4,000 characters of duties or 2,000 characters of qualifications, report a partial read. Never silently truncate it.

| Host observation | Input | Effect on ranking |
| --- | --- | --- |
| `complete` | Both sections and following heading remain visible | Eligible for comparison, subject to all other checks |
| `transient` | Both sections and heading were visible, then the page disappeared | Text informs follow-up order. The job requires review. |
| `partial` | ID, original URL and status only | No fragments scored |
| `unavailable` | ID, original URL and status only | No scraped or inferred substitute |

An observation is a claim made by the host. Jobslug checks its structure and consistency with the snapshot. It cannot authenticate page contents or detect every omitted clause. Use `assessments.unresolved` on the corresponding ID for any remaining mandatory condition. An ignored or unread page cannot qualify under `require_details`. Both duties and requirements already present in a provider response can supply the needed text. A known hard shortfall still excludes a job.

If the ID is unknown, Jobslug returns `unknown_job`. Mismatched or shared links and identities return `detail_mismatch`. Inconsistent versions of a posting or attempts to replace existing content return `conflicting_evidence`. Check the original sources. Never transplant evidence across IDs or edit the snapshot to make a match pass.

## How to read the result

The original location remains in `location`. A second label belongs to `detail_observation.location`. A district and a landmark can refer to the same city. Unresolved or contradictory cities and conflicting districts need review. Check commute requirements separately.

Read `decision` before `cv_alignment`. Missing evidence is unknown. A confirmed shortfall is a conflict. A job titled backend with only frontend ownership needs clarification. A preferred language can be contextual evidence even when it appears in the title. Collaborating with another team cannot establish the work that team performs.

Supported results use `shortlist` and `ordering`. Review uses `review_groups` and `review_ordering`. In detail mode, reviewed descriptions precede unread ones in that queue. Within the same evidence scope, role fit, preferences, cited specialty, direct brief evidence, corroborating duties and a stable ID determine priority. The count of unanswered questions carries no weight. `needs_review` and `excluded` are ID lists. A job in review is never a recommendation.

## What was observed

In one two-page Shanghai backend search, the official MCP returned 36 distinct IDs with original links and no duty or qualification fields. The [provider overview](https://github.com/liepin-tech-2026/liepin-job-mcp) describes detail lookup. The tested interface did not expose a dedicated read operation by ID. The connector calls only `user-search-job`.

Separate checks of three specific original pages exposed duties and requirements before the next section. All three pages later became blank in the in-app browser. One title conflicted with the work described. These observations support testing a conservative review process. They do not establish reliable automated retrieval, general ranking accuracy or permission to collect postings. No real posting text is included in the [offline exercise](../benchmarks/detail_demo.py).
