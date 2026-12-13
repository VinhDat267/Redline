-- Redline backend: read-only database preflight for a Heroku deploy.
--
-- Run it before and after every deploy that ships Alembic migrations:
--   heroku pg:psql -a "$HEROKU_APP" < docs/deploy/heroku-preflight.sql
-- Without a local psql client, use the Postgres image instead:
--   DATABASE_URL="$(heroku config:get DATABASE_URL -a "$HEROKU_APP")" \
--     docker run --rm -i -e DATABASE_URL postgres:17 \
--     sh -c 'PGSSLMODE=require psql "$DATABASE_URL" -v ON_ERROR_STOP=1' < docs/deploy/heroku-preflight.sql
--
-- Everything runs inside a READ ONLY transaction that is rolled back, so the
-- script cannot change data or schema. See docs/deploy/heroku-backend.md.
\pset pager off
\pset footer off
BEGIN READ ONLY;

\echo '== 1. Postgres server version'
SHOW server_version;

\echo '== 2. pgvector (halfvec and HNSW on halfvec need >= 0.7.0; run ALTER EXTENSION vector UPDATE if lower)'
SELECT e.extversion AS installed,
       a.default_version AS available,
       (string_to_array(e.extversion, '.')::int[] >= ARRAY[0, 7, 0]) AS halfvec_ok
FROM pg_extension e
JOIN pg_available_extensions a ON a.name = e.extname
WHERE e.extname = 'vector';

\echo '== 3. Alembic revision (compare with `alembic heads` on the commit you deploy)'
SELECT version_num FROM alembic_version;

\echo '== 4. Embedding column type (halfvec(3072) since revision k5l6m7n8o9p0)'
SELECT format_type(atttypid, atttypmod) AS embedding_vector_type
FROM pg_attribute
WHERE attrelid = 'document_blocks'::regclass AND attname = 'embedding_vector';

\echo '== 5. Embedded blocks (drives migration and index build time)'
SELECT count(*) AS document_blocks,
       count(embedding_vector) AS with_embedding,
       pg_size_pretty(pg_total_relation_size('document_blocks')) AS table_size
FROM document_blocks;

\echo '== 6. Largest embedding component (halfvec holds |x| <= 65504; must have no non-finite values)'
SELECT max(abs(x)) AS max_abs_component,
       count(*) FILTER (WHERE x = 'NaN'::real OR abs(x) = 'Infinity'::real) AS non_finite
FROM (
    SELECT unnest(embedding_vector::vector::real[]) AS x
    FROM document_blocks
    WHERE embedding_vector IS NOT NULL
) components;

\echo '== 7. Memory available to index builds'
SHOW maintenance_work_mem;

\echo '== 8. Database size (compare with the Heroku Postgres plan limit)'
SELECT pg_size_pretty(pg_database_size(current_database())) AS database_size;

\echo '== 9. Foreign keys by ON DELETE policy (a = NO ACTION, c = CASCADE, n = SET NULL)'
SELECT confdeltype::text AS on_delete, count(*) AS foreign_keys
FROM pg_constraint
WHERE contype = 'f'
GROUP BY confdeltype
ORDER BY confdeltype;

\echo '== 10. Columns with more than one foreign key (expect 0 rows; duplicates keep blocking deletes)'
SELECT c.conrelid::regclass::text AS table_name,
       a.attname AS column_name,
       string_agg(c.conname, ', ' ORDER BY c.conname) AS constraint_names
FROM pg_constraint c
JOIN pg_attribute a ON a.attrelid = c.conrelid AND a.attnum = ANY (c.conkey)
WHERE c.contype = 'f'
GROUP BY c.conrelid, a.attname
HAVING count(*) > 1;

ROLLBACK;
