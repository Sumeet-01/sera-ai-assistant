-- ═══════════════════════════════════════════════════════════════════════════════
-- DONNA OS — Multi-layer memory (spec Part B, §21)
-- Extends memory_facts with structured fields; adds relations + feedback.
-- Idempotent: safe to re-run. Apply AFTER 001_core.sql.
-- ═══════════════════════════════════════════════════════════════════════════════

ALTER TABLE memory_facts
  ADD COLUMN IF NOT EXISTS memory_type TEXT DEFAULT 'semantic',
  ADD COLUMN IF NOT EXISTS normalized_value TEXT,
  ADD COLUMN IF NOT EXISTS source_type TEXT DEFAULT 'conversation',
  ADD COLUMN IF NOT EXISTS source_reference TEXT,
  ADD COLUMN IF NOT EXISTS observed_at TIMESTAMPTZ DEFAULT NOW(),
  ADD COLUMN IF NOT EXISTS updated_at TIMESTAMPTZ DEFAULT NOW(),
  ADD COLUMN IF NOT EXISTS last_retrieved_at TIMESTAMPTZ,
  ADD COLUMN IF NOT EXISTS importance_score FLOAT DEFAULT 0.5,
  ADD COLUMN IF NOT EXISTS sensitivity_level TEXT DEFAULT 'normal'
    CHECK (sensitivity_level IN ('normal', 'private', 'sensitive')),
  ADD COLUMN IF NOT EXISTS confirmation_status TEXT DEFAULT 'stated'
    CHECK (confirmation_status IN ('explicit', 'stated', 'observed', 'inferred')),
  ADD COLUMN IF NOT EXISTS access_scope TEXT DEFAULT 'owner',
  ADD COLUMN IF NOT EXISTS retention_policy TEXT DEFAULT 'permanent',
  ADD COLUMN IF NOT EXISTS expiration_date TIMESTAMPTZ,
  ADD COLUMN IF NOT EXISTS supersedes_memory_id UUID,
  ADD COLUMN IF NOT EXISTS tags JSONB DEFAULT '[]'::jsonb,
  ADD COLUMN IF NOT EXISTS metadata JSONB DEFAULT '{}'::jsonb,
  ADD COLUMN IF NOT EXISTS active_status TEXT DEFAULT 'active'
    CHECK (active_status IN ('active', 'superseded', 'expired', 'deleted'));

CREATE INDEX IF NOT EXISTS idx_memory_facts_type
  ON memory_facts(user_id, memory_type, active_status);
CREATE INDEX IF NOT EXISTS idx_memory_facts_expiration
  ON memory_facts(expiration_date) WHERE expiration_date IS NOT NULL;

-- Lightweight personal knowledge-graph edges (§28). No graph DB needed
-- at single-owner scale; edges never grant privileges.
CREATE TABLE IF NOT EXISTS memory_relations (
  id UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
  user_id UUID REFERENCES profiles(id) ON DELETE CASCADE,
  subject TEXT NOT NULL,
  relation TEXT NOT NULL,
  object TEXT NOT NULL,
  confidence FLOAT DEFAULT 1.0,
  source TEXT DEFAULT 'conversation',
  created_at TIMESTAMPTZ DEFAULT NOW(),
  updated_at TIMESTAMPTZ DEFAULT NOW()
);
CREATE INDEX IF NOT EXISTS idx_memory_relations_user
  ON memory_relations(user_id, subject);

-- Structured feedback (§31): corrections/preferences with provenance.
CREATE TABLE IF NOT EXISTS memory_feedback (
  id UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
  user_id UUID REFERENCES profiles(id) ON DELETE CASCADE,
  category TEXT NOT NULL
    CHECK (category IN ('factual','style','pronunciation','tool','memory','reasoning','tone')),
  content TEXT NOT NULL,
  source_reference TEXT,
  confidence FLOAT DEFAULT 1.0,
  created_at TIMESTAMPTZ DEFAULT NOW()
);
CREATE INDEX IF NOT EXISTS idx_memory_feedback_user
  ON memory_feedback(user_id, created_at DESC);

-- updated_at maintenance for memory_facts (column added above)
CREATE OR REPLACE TRIGGER memory_facts_updated_at
  BEFORE UPDATE ON memory_facts FOR EACH ROW EXECUTE FUNCTION update_updated_at();
