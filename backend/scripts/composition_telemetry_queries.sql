-- v2.2 §3.7 — Composition Layer telemetry queries.
--
-- Spec targets (rolling 7-day and 30-day windows; 30-day for trend reporting):
--   over_composition_rate   target < 10%
--   under_composition_rate  target < 5%
--   description_acceptance  target > 85%
--   description_fallback    target < 2%
--
-- Run via `psql $DATABASE_URL -f composition_telemetry_queries.sql` or a single
-- query at a time. All four are read-only.


-- =====================================================================
-- 1. OVER-COMPOSITION RATE (spec §3.7)
-- Of auto-composed commitments, percentage the user splits within 7 days
-- of creation. Target <10%.
-- =====================================================================
WITH composed AS (
    SELECT id, "createdAt"
    FROM commitments
    WHERE "compositionOrigin" = 'composed'
      AND "createdAt" > now() - interval '30 days'
),
splits AS (
    SELECT DISTINCT cel."commitmentId" AS id
    FROM commitment_event_log cel
    JOIN composed c ON c.id = cel."commitmentId"
    WHERE cel."eventType" = 'composition_split'
      AND cel."createdAt" - c."createdAt" <= interval '7 days'
)
SELECT
    'over_composition_rate' AS metric,
    (SELECT COUNT(*) FROM splits) AS split_count,
    (SELECT COUNT(*) FROM composed) AS total_composed,
    ROUND(
        100.0 * (SELECT COUNT(*) FROM splits)::numeric
        / NULLIF((SELECT COUNT(*) FROM composed), 0),
        2
    ) AS rate_percent,
    10.0 AS target_max_percent;


-- =====================================================================
-- 2. UNDER-COMPOSITION RATE (spec §3.7)
-- Of standalone (passthrough) commitments, percentage the user manually
-- merges with another from the same source within 7 days. Target <5%.
-- =====================================================================
WITH standalones AS (
    SELECT id, "sourceId", "createdAt"
    FROM commitments
    WHERE "compositionOrigin" = 'single_atomic'
      AND "outputClass" = 'user_commitment'
      AND "createdAt" > now() - interval '30 days'
),
merges AS (
    -- Each manual merge event carries source_commitment_ids[] in its payload.
    -- A standalone is "manually merged" iff its id appears in that array
    -- within 7 days of its creation.
    SELECT DISTINCT
        jsonb_array_elements_text(cel.payload->'source_commitment_ids')::uuid AS commitment_id,
        cel."createdAt" AS merged_at
    FROM commitment_event_log cel
    WHERE cel."eventType" = 'composition_manual_merge'
      AND cel."createdAt" > now() - interval '30 days'
),
merged_standalones AS (
    SELECT s.id
    FROM standalones s
    JOIN merges m ON m.commitment_id = s.id
    WHERE m.merged_at - s."createdAt" <= interval '7 days'
)
SELECT
    'under_composition_rate' AS metric,
    (SELECT COUNT(*) FROM merged_standalones) AS merged_count,
    (SELECT COUNT(*) FROM standalones) AS total_standalones,
    ROUND(
        100.0 * (SELECT COUNT(*) FROM merged_standalones)::numeric
        / NULLIF((SELECT COUNT(*) FROM standalones), 0),
        2
    ) AS rate_percent,
    5.0 AS target_max_percent;


-- =====================================================================
-- 3. DESCRIPTION ACCEPTANCE RATE (spec §3.7)
-- Of composed commitments accepted, percentage where description is
-- byte-identical to the LLM output at the click moment. Target >85%.
-- description_byte_identical is logged onto the accept human_action event.
-- =====================================================================
WITH accepts AS (
    SELECT
        cel."commitmentId",
        (cel.payload->>'description_byte_identical')::boolean AS byte_identical
    FROM commitment_event_log cel
    WHERE cel."eventType" = 'human_action'
      AND cel.payload->>'action' = 'accepted'
      AND cel."createdAt" > now() - interval '30 days'
      AND cel.payload ? 'description_byte_identical'
)
SELECT
    'description_acceptance_rate' AS metric,
    COUNT(*) FILTER (WHERE byte_identical) AS accepted_byte_identical,
    COUNT(*) AS total_composed_accepts,
    ROUND(
        100.0 * COUNT(*) FILTER (WHERE byte_identical)::numeric / NULLIF(COUNT(*), 0),
        2
    ) AS rate_percent,
    85.0 AS target_min_percent
FROM accepts;


-- =====================================================================
-- 4. DESCRIPTION FALLBACK RATE (spec §3.7)
-- Of composition events, percentage where description came from template
-- fallback rather than the LLM. Target <2%.
-- =====================================================================
WITH composition_events AS (
    SELECT
        cel."commitmentId",
        cel.payload
    FROM commitment_event_log cel
    WHERE cel."eventType" = 'composition_composed'
      AND cel."createdAt" > now() - interval '30 days'
),
fallback_events AS (
    SELECT COUNT(*) AS n FROM composition_events
    WHERE payload->>'description_source' = 'fallback'
)
SELECT
    'description_fallback_rate' AS metric,
    (SELECT n FROM fallback_events) AS fallback_count,
    (SELECT COUNT(*) FROM composition_events) AS total_composition_events,
    ROUND(
        100.0 * (SELECT n FROM fallback_events)::numeric
        / NULLIF((SELECT COUNT(*) FROM composition_events), 0),
        2
    ) AS rate_percent,
    2.0 AS target_max_percent;


-- =====================================================================
-- BONUS: Recent composition decisions (operational sanity check).
-- Last 100 composition decisions across all users.
-- =====================================================================
SELECT
    "createdAt",
    payload->>'source_id' AS source_id,
    (payload->>'is_composed')::boolean AS composed,
    payload->>'atomic_count' AS atomic_count,
    payload->'rule_match_signature'->>'decision' AS decision,
    payload->'rule_match_signature'->>'rule_failed' AS rule_failed
FROM commitment_event_log
WHERE "eventType" = 'composition_decision'
ORDER BY "createdAt" DESC
LIMIT 100;
