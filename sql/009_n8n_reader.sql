-- A login for n8n, scoped to the analytics contract like metabase_reader.
--
-- n8n runs as its own Compose project and reaches Postgres over the external
-- `barkeep_data` network (deploy/compose.n8n.lan.yaml). It is a separate role
-- from metabase_reader so one consumer can be rotated or revoked without the
-- other. It inherits analytics_reader and therefore reads the analytics views
-- but not `core`.
--
-- No password here: this file is committed, and `ALTER ROLE ... PASSWORD` puts
-- the value in the repository and in shell history. Set it once, out of band:
--
--     ./scripts/compose.sh exec db psql -U barkeep -d barkeep \
--       -c '\password n8n_reader'
--
-- (`psql`'s `\password` prompts, hashes locally, and sends only the hash.)
DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'n8n_reader') THEN
        CREATE ROLE n8n_reader LOGIN IN ROLE analytics_reader;
    ELSE
        -- Already created, e.g. by a re-run. GRANT is a no-op if it is held.
        GRANT analytics_reader TO n8n_reader;
    END IF;
END
$$;
