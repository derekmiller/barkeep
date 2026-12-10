-- A login for the BI tool, so the analytics/core split is enforced by Postgres.
--
-- `analytics_reader` is NOLOGIN: it is a membership, not an account. The only
-- way to use it is `SET ROLE` as its owner (the migration user), and a BI tool
-- that connects as the owner keeps the owner's privileges while appearing to
-- obey the contract. This role is what Metabase actually logs in as, so a query
-- against `core` fails with `InsufficientPrivilege` rather than working because
-- nobody said no.
--
-- No password here: this file is committed, and `ALTER ROLE ... PASSWORD` puts
-- the value in the repository and in shell history. Set it once, out of band:
--
--     ./scripts/compose.sh exec db psql -U barkeep -d barkeep \
--       -c '\password metabase_reader'
--
-- (`psql`'s `\password` prompts, hashes locally, and sends only the hash.)
DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'metabase_reader') THEN
        CREATE ROLE metabase_reader LOGIN IN ROLE analytics_reader;
    ELSE
        -- Already created, e.g. by a re-run. GRANT is a no-op if it is held.
        GRANT analytics_reader TO metabase_reader;
    END IF;
END
$$;
