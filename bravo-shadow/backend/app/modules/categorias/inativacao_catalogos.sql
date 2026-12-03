-- Draft for the consolidated release; review and test before production.
-- Existing rows remain active, identifiers and foreign keys are unchanged.
BEGIN;
ALTER TABLE bravo_shadow.categorias ADD COLUMN IF NOT EXISTS inativado_em timestamptz;
ALTER TABLE bravo_shadow.motivos_acerto ADD COLUMN IF NOT EXISTS inativado_em timestamptz;
-- No additional public access. Backend role permissions and RLS must be
-- verified separately before deploying routes that write this column.
COMMIT;
