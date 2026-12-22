-- Down for 20261221000400_audit_chain_append_owner_rights.sql.
--
-- The migration changed no body and no data: it turned the chain append into a SECURITY
-- DEFINER function with a pinned search_path. So the inverse is those two attributes back to
-- their defaults, not a rewrite of the body - 20261221000200's version is still what is
-- installed and stays installed.
--
-- BE CLEAR ABOUT WHAT THIS RESTORES. On the documented runtime role this puts the launch
-- blocker back: the append is an UPDATE of audit_logs that app_user is forbidden to make, so
-- every audited write fails at COMMIT with "permission denied for table audit_logs" - a
-- branch, a user, a sale, a return, a shift and a close. It exists because a migration that
-- cannot be rolled back is a migration nobody can test the failure of.
ALTER FUNCTION public.audit_chain_append() SECURITY INVOKER;
ALTER FUNCTION public.audit_chain_append() RESET search_path;
