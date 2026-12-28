-- A login for an agent querying the analytics contract, scoped like the other
-- read-only consumers (metabase_reader in 005, n8n_reader in 009).
--
-- Postgres MCP Pro reaches Postgres over the external `barkeep_data` network
-- as this role. It is separate from metabase_reader and n8n_reader so it can
-- be rotated or revoked without disturbing BI or automation. It inherits
-- analytics_reader and therefore reads the analytics views but not `core`.
--
-- The role defaults are defence in depth: even if a client forgets to start a
-- read-only transaction or passes an unrestricted MCP mode, sessions cannot
-- write and are bounded in run time.
--
-- No password here: this file is committed, and `ALTER ROLE ... PASSWORD` puts
-- the value in the repository and in shell history. Set it once, out of band:
--
--     ./scripts/compose.sh exec db psql -U barkeep -d barkeep \
--       -c '\password agent_reader'
--
-- (`psql`'s `\password` prompts, hashes locally, and sends only the hash.)
DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'agent_reader') THEN
        CREATE ROLE agent_reader LOGIN IN ROLE analytics_reader;
    ELSE
        -- Already created, e.g. by a re-run. GRANT is a no-op if it is held.
        GRANT analytics_reader TO agent_reader;
    END IF;
END
$$;

ALTER ROLE agent_reader SET default_transaction_read_only = on;
ALTER ROLE agent_reader SET statement_timeout = '30s';
ALTER ROLE agent_reader SET idle_in_transaction_session_timeout = '60s';
