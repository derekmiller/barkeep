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

## Where each file goes

| File | Destination |
|---|---|
| `AGENTS.md` | The agent's **system prompt**. Keep it out of the knowledge base so safety and metric rules are present on every turn. |
| `skills/barkeep-analytics/SKILL.md` | The workspace **Skills** section (or `.opencode/skills/` for a file-based agent). |
| `docs/analytics-contract.md`, `schema/analytics-views.md`, `business-context.md`, `queries/recipes.sql` | Bundle as supporting files inside the skill, or put them in the **knowledge base**. |
| `evaluation.md` | Do not upload; keep it as an offline smoke-test checklist. |

Do not also upload `AGENTS.md` or `SKILL.md` to the knowledge base — one copy
avoids drift.

## MCP connection

- Host agents: `http://127.0.0.1:8765/mcp` (Streamable HTTP, no auth).
- Open WebUI: `http://postgres-mcp:8000/mcp` over the private `barkeep-mcp` network.
- Expose `execute_sql` and `explain_query` to the agent; metadata tools such as
  `list_objects` / `get_object_details` are optional.
- Enable the `barkeep-analytics` skill on the model alongside the Postgres MCP
  tools.
- Never place the `agent_reader` password or `DATABASE_URI` in the workspace.

## Open WebUI setup

1. Paste `AGENTS.md` into the model's system prompt.
2. In **Workspace → Skills**, create or import a skill from
   `skills/barkeep-analytics/SKILL.md`. The YAML frontmatter (`name`,
   `description`) is used by Open WebUI and can be uploaded as-is.
3. Attach the supporting files (`docs/analytics-contract.md`,
   `schema/analytics-views.md`, `business-context.md`, `queries/recipes.sql`)
   to the skill package, or add them to the knowledge base. The skill and
   prompt refer to these by name; if they live in the knowledge base rather
   than as skill files, the agent consults the knowledge base instead of
   reading paths.
4. Enable the skill and the Postgres MCP tools on the model.
5. Run the prompts in `evaluation.md` as a smoke test. Do not upload
   `evaluation.md` itself.

Skills are loaded progressively by the model, so operating rules that must
never be missed (analytics-only access, default venue `Bay_Horse_Tavern`,
`base_price` is not revenue, items grouped by `item_id`) stay in `AGENTS.md` in
the system prompt rather than relying on the skill.

## Keeping the files current

- `docs/analytics-contract.md` is owned by barkeep; re-copy it whenever the
  contract changes.
- `schema/analytics-views.md` is a snapshot generated from migrations. Refresh
  it after a migration adds or changes an `analytics` view. The SQL to
  regenerate the column list is in the file and is also available through the
  MCP `execute_sql` tool.
- `business-context.md` contains deployment-specific placeholders marked
  `TODO`; fill those in for the venue(s) the agent serves.
