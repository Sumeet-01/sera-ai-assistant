# DONNA OS — Database Migrations (canonical folder)

**This folder is the single source of truth for all SQL migrations.**
Everything that used to live under `infrastructure/supabase/migrations/`
was consolidated here (that folder now only points here).

Apply in filename order. Every script is idempotent (`IF NOT EXISTS` /
`ON CONFLICT DO NOTHING` / `CREATE OR REPLACE`), so re-running is safe.

| File | Contents |
|---|---|
| `001_core.sql` | Core local schema: profiles, sessions, messages, memory_facts (base), procedures, tasks, execution_logs, indexes, updated_at triggers, dev profile seed. Consolidated from the former `001_local.sql`. |
| `002_memory_layers.sql` | Multi-layer memory: structured memory_facts columns (type, importance, sensitivity, confirmation, expiration, supersedes, tags/metadata, active_status), `memory_relations` (knowledge graph), `memory_feedback`. |
| `supabase-variant-001_initial.sql.txt` | **Reference only — not executed locally.** The old Supabase-cloud variant (auth.users FK + RLS). Kept for audit; the `.txt` suffix ensures Docker/Postgres init never runs it. |

## How they run

- **Fresh Docker volume**: `docker-compose.yml` mounts this folder to
  `/docker-entrypoint-initdb.d/` — Postgres runs `001` then `002`
  automatically on first initialization only.
- **Existing database**: Postgres init scripts do **not** re-run on an
  existing volume. Apply manually, in order:

  ```bash
  docker exec -i <postgres-container> psql -U sera -d sera -v ON_ERROR_STOP=1 < migrations/001_core.sql
  docker exec -i <postgres-container> psql -U sera -d sera -v ON_ERROR_STOP=1 < migrations/002_memory_layers.sql
  ```

- **Verification (scratch DB)**: create a throwaway database, apply
  001+002 twice, confirm tables/columns, drop it (see git history /
  session report for the exact commands used).

Not SQL: Qdrant collections (`sera_semantic`, `sera_episodic`) are
created by application code (`backend/memory/semantic.py:init_collections`
and `infrastructure/qdrant/collections.py`). Redis needs no schema.
Biometric templates live in `data/identities.json`, never in SQL tables.

## Rules for new migrations

1. Next number at the front of the filename (`003_*.sql`).
2. Idempotent only — a migration that fails on re-run is a bug.
3. One concern per file; update this table when adding one.
4. Application code must tolerate pre-migration schema (fallback
   paths) until the migration is applied everywhere.
