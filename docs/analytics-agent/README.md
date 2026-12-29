# Barkeep analytics agent

This directory is a ready-to-copy agent workspace for answering questions about
barkeep's Postgres analytics views through Postgres MCP Pro.

## Install into an agent workspace

Copy the contents of this directory to the workspace root, and add the existing
barkeep contract beside it:

```bash
cp -R docs/analytics-agent/. /path/to/agent-workspace/
mkdir -p /path/to/agent-workspace/docs
cp docs/analytics-contract.md /path/to/agent-workspace/docs/analytics-contract.md
```

The resulting workspace layout is:

```text
AGENTS.md
business-context.md
evaluation.md
docs/analytics-contract.md
schema/analytics-views.md
skills/barkeep-analytics/SKILL.md
queries/recipes.sql
```

## MCP connection

- Host agents: `http://127.0.0.1:8765/mcp` (Streamable HTTP, no auth).
- Open WebUI: `http://postgres-mcp:8000/mcp` over the private `barkeep-mcp` network.
- Expose `execute_sql` and `explain_query` to the agent; metadata tools such as
  `list_objects` / `get_object_details` are optional.
- Never place the `agent_reader` password or `DATABASE_URI` in the workspace.

## Keeping the files current

- `docs/analytics-contract.md` is owned by barkeep; re-copy it whenever the
  contract changes.
- `schema/analytics-views.md` is a snapshot generated from migrations. Refresh
  it after a migration adds or changes an `analytics` view. The SQL to
  regenerate the column list is in the file and is also available through the
  MCP `execute_sql` tool.
- `business-context.md` contains deployment-specific placeholders marked
  `TODO`; fill those in for the venue(s) the agent serves.
