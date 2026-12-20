# Release notes

## 0.1.0 · 2026-12-20

Jobslug offers read-only Liepin search, exact ID deduplication, group-aware ranking and a local comparison against cited CV facts through two MCP tools and a JSON CLI.

- This first public release includes an [MIT license](LICENSE), English and Chinese guides, a bundled agent skill and an offline demo.
- The local ranker accepts individual, host-observed posting details for the current snapshot. It validates the ID, original URL, title, company and section boundaries. It preserves both location labels and the original snapshot.
- A backend title with conflicting frontend duties needs review. Qualifications now distinguish required skills from preferences in mixed sentences. A career total alone cannot establish time in a specific role.
- A repeated degree can be checked against the same education reference. Conflicting degrees and unverified majors remain open. Degree and employment checks earn no specialty credit.
- `review_groups` now reflects the selected CV and preferences. `review_ordering` explains the first decisive difference between groups. Unread variants cannot take priority over inspected evidence in detail mode.
- The [offline detail comparison](benchmarks/detail_demo.py) exercises four fictional CVs against three jobs. The original summary-only flow remains available without additional inputs.

### Known limits

Live search can return summaries alone. Full-page retrieval is not built into the connector. A transient, incomplete or missing observation cannot establish a verified match. Host-supplied facts and the parser’s interpretation still need human judgment. Local geographic coverage is limited. Live empty-response semantics and independent ranking quality remain unverified. Nothing in this version sends applications or messages.
