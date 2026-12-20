# DONNA Cognitive Architecture (Advanced Intelligence Pass)

What was built on top of the personality architecture
(`docs/PERSONALITY.md`), what was deliberately **not** built, and how
the remaining pieces should be evaluated. No placeholder is described
as completed intelligence.

## Baseline measured first (`scripts/benchmark_conversation.py`)

| Path | Before | After |
|---|---|---|
| WS greeting e2e (`/ws/{dev}`, "Hey Donna") | **1071 ms** | **4.1 ms** |
| `run_agent` greeting | 1073 ms | 0.1 ms* |
| HTTP `/health` median | 4.7 ms | 3.1 ms |
| `build_prompt` | 0.01 ms | ~0 ms |

\* In-process benchmark transport; the greeting no longer waits on
LLM intent classification or semantic embedding retrieval at all.
Run it yourself: `backend/.venv/bin/python scripts/benchmark_conversation.py`.

Root causes found: (1) every turn paid an LLM `classify_intent` call
before routing — even greetings; (2) semantic retrieval (embedding
round-trip) gated first token with no timeout; (3) deterministic
replies were computed *after* classify+retrieve in WS; (4) no latency
instrumentation existed to see any of this.

**Fixes**: deterministic-first execution (greetings/returns/privacy
guard skip classify+retrieve in both `run_agent` and WS);
heuristic-first intent (plain chat never calls the LLM; only
tool-plausible messages classify via model); retrieval raced against
`DONNA_MEMORY_RETRIEVAL_TIMEOUT_MS` (default 1500) degrading to
episodic/keyword context; exact-text embedding cache (256 entries);
`backend/core/perf.py` percentile monitor (p50/p95/p99, counts only)
wired into classify/retrieve/WS-first-token/turn, STT, TTS and memory
extraction — exposed at `GET /health/perf`.

## Real-time conversation (§2–§12) — what exists, what changed

Already streaming before this pass: WS token streaming from
Ollama/Gemini, frontend sentence-chunked progressive TTS (first
sentence speaks while the rest generates), interim Web-Speech
captions, mic pre-warm, VAD utterance detection, barge-in watch.

Added this pass:

- **Hybrid turn detection** (`frontend/src/lib/turnDetection.ts`):
  adaptive silence threshold learned from this speaker's continuation
  gaps (median×1.5, clamped 550–1600 ms, default 850) + semantic
  completeness on the interim transcript (trailing Hinglish/Devanagari
  conjunctions, commas, hesitations extend the wait ≤900 ms).
  Verified by compiling the module and executing assertions in Node.
- **Stale-response rejection**: every WS turn carries a client
  `response_id` echoed on token/response_done events; after barge-in
  the client clears its active id and late tokens are dropped.
  Barge-in now fires at ~200 ms (2×100 ms loud ticks, was ~300 ms) and
  sends an `interrupt` event with the actually-played text, stored in
  working memory so follow-ups don't assume unplayed text was heard.
- **Pronunciation layer** (`backend/perception/pronunciation.py`):
  display text untouched; Hindi speech path normalizes via a
  persistent dictionary (built-ins fix DONNA→सेरा, Sangwan, API,
  backend, database…) + Sumeet's corrections
  (`PUT /api/v1/perception/pronunciation`, stored in
  `data/pronunciation.json`). Eval set: `docs/pronunciation-evaluation.json`
  (text-level; audio listening remains manual).
  **Measured fix (user-reported "code→chode"):** the old pipeline
  transliterated *all* words to Devanagari, garbling unmapped English.
  Round-trip eval (`scripts/eval_pronunciation.py`, synth→STT→score):
  legacy 10–13/22 English words preserved → **segmented (Hindi→
  Devanagari, English→Latin) + `eleven_multilingual_v2` 17–18/22**,
  code/debug/error/fix 4/4, machine-learning sentence 5/5. Segmenter
  uses a Hindi-core set + curved loanword map + a 207k-word English
  lexicon (`backend/perception/data/english_words.txt.gz`), defaulting
  unknowns to Latin. Results: `docs/pronunciation-eval-results.json`.
  Caveat: round-trip STT romanizes Hindi-accented borrowings
  ("detaabes/ptimaaiz"), so exact-word scores understate human
  intelligibility for those words.
  Local-chain measurement (`scripts/eval_local_tts.py`, zero tokens):
  Lekha-segmented 26/36 (Hindi 14/14) > Kokoro-segmented 23/36 >
  Kokoro-legacy-transliteration 16/36 — hence Lekha-first locally.

Deliberately **not** adopted (honest blockers, not oversights):

- **Streaming ASR providers** (Deepgram/Azure/OpenAI Realtime…): no
  credentials exist in this deployment; Gemini cloud STT over the
  completed utterance remains the authority, with interim partials
  used for turn detection only. Never act on partials.
- **Frame-level streaming TTS**: ElevenLabs/Edge already stream
  internally but the viseme pipeline needs a complete utterance WAV;
  sentence-level incremental synthesis is the current granularity.
  Revisit if a streaming viseme contract is built.

## Memory (§13–§24)

Storage: existing Postgres `memory_facts` + Qdrant mirror, extended by
migration `migrations/002_memory_layers.sql` (all SQL lives in `/migrations`)
(columns: memory_type, normalized_value, source_type/reference,
observed/updated/last_retrieved, importance, sensitivity, confirmation
status, access scope, retention, expiration, supersedes, tags,
metadata, active_status; plus `memory_relations` and
`memory_feedback` tables). **Apply 002 on fresh installs**; code
falls back to basic columns pre-migration. Applied live in dev.

Layers implemented:

- **Working** (`backend/memory/working.py`, Redis with in-memory
  fallback): now actually wired — session topic/intent/tools/pending
  approval/interruption are stored per turn and injected as bounded
  working context.
- **Semantic**: async extraction (`backend/memory/extraction.py`)
  after each turn for verified speakers: deterministic Hinglish/
  English extractors (preferences, projects, procedural, prospective
  with `kal/parso`/weekday due dates, episodic outcomes) + a strict,
  allowlist-validated LLM pass when heuristics find nothing.
  Guards: hypotheticals/jokes/quotes never stored; sensitive-looking
  content never auto-stored; dedup; contradictory preferences
  supersede (old row marked + Qdrant point deleted).
- **Hybrid retrieval** (`backend/memory/retrieval.py`): semantic
  score + keyword overlap + importance + confidence rerank, timeout
  raced, top-5 only injected.
- **Procedural / prospective**: extracted as typed memories;
  prospective items with real due dates surface proactively on WS
  connect (`proactive_suggestion`), cooldown-gated, disable via
  `DONNA_PROACTIVE_ENABLED=false`.
- **Relationship/profile**: canonical owner config stays in
  `backend/core/personality.py` (code, not conversation-writable);
  the knowledge graph (`backend/memory/graph.py`, JSON store — no
  Neo4j at this scale) holds entity edges with confidence/provenance.
- **Feedback** (§31): explicit phrases update Bayesian length
  preference (`backend/memory/preferences.py`, rollback-capable),
  pronunciation corrections (applied immediately), and audit rows in
  `memory_feedback`. Silence/interruption are never treated as feedback.

Toggles (server env): `DONNA_MEMORY_ENABLED` (default on),
`DONNA_BEHAVIORAL_LEARNING_ENABLED` (on), `DONNA_PROACTIVE_ENABLED`
(on — only fires for real dated items).

## Behavioural learning & ML (§25–§34) — honest scope

- **Patterns** (`backend/memory/patterns.py`): EWMA confidence over
  observation counts; surfaced only at ≥3 observations with evidence
  notes and uncertainty phrasing; contradictions decay. No raw
  audio/video surveillance; learned only from authorized turns.
- **Online learning**: Bayesian Beta preference counts (above). No
  River/scikit-learn dependency was added — for a 1-D preference a
  closed-form estimator is more reliable and inspectable than an
  incremental classifier; revisit only with evaluation data.
- **No fine-tuning, no weight updates.** Foundation model unchanged;
  learning = memory + preferences + pronunciation + patterns above.
  A controlled LoRA/PEFT pipeline remains future work pending a
  curated, consented dataset and an evaluation harness (§33).

## Emotional intelligence (§35–§37)

`backend/emotion/context.py`: text-cue-only, confidence-scored,
120-second expiring context (frustrated/excited/tired/uncertain/
urgent/vulnerable) injected as adaptive guidance ("first understand
the problem…"). In-memory only, never persisted as a label on Sumeet,
never framed as mind-reading.

## Truthfulness (§38–§41)

Already in the canonical personality (disagree-structure, honesty
section). This pass adds: planner instruction to never invent
capabilities, perf/extraction honesty (summaries report real counts),
and tests asserting the rules exist in the prompt. Anti-sycophancy
behaviour itself is an LLM-quality property — validated by the
prompt tests, not by live-model answers in CI.

## Model routing (§44–§47)

Existing intent→model map retained; this pass adds deterministic and
heuristic fast paths ahead of it (the cheapest correct route), plus
the retrieval timeout and embedding cache. Background tasks
(extraction, graph, embeddings, patterns) run as asyncio tasks after
persistence — never on the spoken path; failures are logged and
dropped, never retried into the conversation.

## Testing

`backend/tests/test_cognitive.py` (21 tests): deterministic fast path
skips LLM/retrieval (asserted by monkeypatched booms), heuristic
intent, perf percentiles, emotional context, Bayesian preference +
rollback, pattern thresholds, graph dedup, pronunciation dataset +
correction persistence, extraction guards (hypothetical/sensitive),
prospective due parsing, feedback detection, supersede detection,
LLM-extractor validation (mocked), mock-DB store path, memory-disable
switch, rerank ordering, working-memory roundtrip, proactive cooldown,
`/health/perf` shape. Plus: Node execution of `turnDetection.ts`
assertions, `next build`, and the before/after benchmark above.

Known gaps (manual/hardware): real-audio latency (mic→STT→first
audible word), interruption feel with real speakers/echo, TTS audio
quality on the pronunciation dataset, camera/voice accuracy.

## Second-tranche additions

- **Consolidation rewritten on Postgres** (`backend/memory/consolidation.py`,
  previously dead Supabase code): duplicate merging (keep highest
  confidence, supersede rest), overdue-prospective expiry, old
  temporary-episodic expiry; runs periodically from app lifespan.
- **Critical evaluation** (§39): decision-shaped turns (deep tier or
  decision cues) get an injected evidence/assumptions/risks section;
  `reasoning_tier` metadata on every turn.
- **Knowledge-graph Postgres mirror**: extraction also writes
  `memory_relations` rows (migration 002 table now actually used).
- **Fine-tune dataset infra-lite** (§33): `backend/memory/dataset.py`
  + `scripts/export_finetune_dataset.py` (consent/status filter,
  sensitive filter, dedup, deterministic_hash split). No training.
- **INTERRUPTED avatar state** (§11): brief pose on barge-in.
- **Memory retrieval evaluation** (§54): Hinglish precision@2 dataset
  test over the reranker (simulated corpus).

## 60-section coverage map (honest)

Covered = implemented + tested at the stated level. Partial = v1
subset works, remainder noted. Deferred = deliberately not built
(blocker/reason in docs above).

- §1 Process/baseline: Covered · §2 Human conversation: Partial
  (token+sentence streaming; STT utterance-based) · §3 Streaming audio
  input: Partial (persistent client mic/VAD; no server frame stream) ·
  §4 Streaming ASR: Partial (Gemini utterance + WebSpeech interim;
  no streaming provider credentials) · §5 Turn detection: Covered ·
  §6 Response streaming: Covered · §7 Streaming TTS: Partial
  (sentence-incremental; provider stream buffered for visemes) ·
  §8 Pronunciation: Partial (text layer covered; audio eval manual) ·
  §9 Voice delivery: Covered · §10 Interruption: Partial (~200ms
  client stop + stale-drop; server generation not task-cancelled) ·
  §11 State machine: Covered · §12 Latency targets: Partial
  (fast paths measured; full audio loop manual)
- §13 Memory philosophy: Covered · §14 Working: Covered ·
  §15 Semantic: Covered · §16 Episodic: Partial (extraction v1) ·
  §17 Procedural: Partial (v1 typed extraction) · §18 Relationship:
  Covered · §19 Prospective: Covered (v1, real due dates only) ·
  §20 Extraction pipeline: Covered · §21 Data model: Covered
  (migration 002) · §22 Storage: Covered (existing stack chosen) ·
  §23 Hybrid retrieval: Covered (v1 rerank; embedding-model benchmark
  deferred) · §24 Consolidation: Covered
- §25 Behavioural intelligence: Covered (v1, explicit signals only) ·
  §26 Pattern engine: Covered (v1 EWMA/frequency) · §27 Confidence:
  Covered · §28 Knowledge graph: Covered (v1 JSON + Postgres mirror)
- §29 Learning definition: Covered · §30 Online ML: Partial
  (Bayesian only; River/sklearn deferred with justification) ·
  §31 Feedback: Covered · §32 Deep learning: Partial (existing
  pretrained face/voice/embeddings only; no new DL models) ·
  §33 Fine-tuning: Partial (dataset infra only; training deferred) ·
  §34 Improvement loop: Partial (memory/prefs loop live; trainer
  deployment gates documented, not automated)
- §35 Emotional understanding: Covered (v1 text cues) · §36 Emotional
  context: Covered · §37 Response policy: Covered
- §38 Truth principle: Covered · §39 Critical thinking: Covered ·
  §40 Anti-sycophancy: Covered (prompt + scenario tests) ·
  §41 Factual accuracy: Covered
- §42 Anticipation: Covered (v1) · §43 Proactive relevance: Partial
  (cooldown yes; scoring minimal)
- §44 Architecture: Covered · §45 Model routing: Partial
  (tier+intent; quality/latency eval per-tier manual) · §46 Async:
  Covered · §47 Resource optimisation: Partial (cache/timeout/pools)
- §48 Owner-specific learning: Covered · §49 Privacy controls:
  Partial (env toggles + existing UI; no memory-export endpoint) ·
  §50 Learning protection: Covered
- §51 UI preservation: Covered · §52 Avatar sync: Covered
- §53 Conversation tests: Partial (unit/benchmark; live audio manual) ·
  §54 Memory evaluation: Covered (v1 simulated dataset) ·
  §55 Behavioural evaluation: Covered (v1) · §56 Personality/
  truthfulness evaluation: Covered (prompt-level; live answers not
  asserted) · §57 Performance monitoring: Covered
- §58 Roadmap order: Covered · §59 Reporting: Covered ·
  §60 Directive: Covered (ongoing)
