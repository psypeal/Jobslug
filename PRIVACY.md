# Privacy and data flow

Jobslug runs as a CLI or local MCP process. There is no shared Jobslug account or hosted database.

| Data | Destination | Lifetime in Jobslug |
| --- | --- | --- |
| Role, city and numeric page | Liepin’s official MCP for authorized live search | In the local search snapshot |
| Token | The same fixed HTTPS endpoint during live requests | Memory of the configured process |
| Returned job fields, source positions and links | Local process and the requesting agent or CLI | Up to eight server snapshots for up to 15 minutes each |
| Cited CV facts, preferences and optional detail observations | Local ranker and the requesting host | One ranking call |
| Fictional demo data | Local process | Bundled with the package |

The public `check` command sends protocol metadata without a credential. The live connector sends MCP protocol metadata and search fields. Jobslug does not use cookies, follow redirects or open job links. It provides no profile, messaging, CV upload or application tool. A separate host browser may send its own network requests and retain history when the user asks it to inspect a posting.

Use separate server processes for different accounts. Pass credentials through the host’s private environment or the masked terminal prompt. Never provide a token to a model. Use short references to professional facts in the selected CV. Omit names, contact details, photos and unrelated personal information. Keep the CV itself with the chosen host.

The host can retain inputs, job excerpts, decisions or terminal output independently. Check its settings before handling sensitive information. Avoid storing snapshots on disk. If a credential is exposed, revoke or replace it through the provider and restart the local process. Keep real data out of issues, tests, screenshots and commits.

See [the workflow](docs/agent-workflow.md) for the limits of the evidence and [security reporting](SECURITY.md) for reporting a problem.
