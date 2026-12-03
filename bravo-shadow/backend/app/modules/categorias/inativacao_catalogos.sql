-- Production release draft: apply before publishing the new backend.
-- Confirm the deployed backend uses bravo_shadow_auth_preview first.
-- Existing rows remain active; identifiers and foreign keys are unchanged.
BEGIN;
ALTER TABLE bravo_shadow.categorias ADD COLUMN IF NOT EXISTS inativado_em timestamptz;
ALTER TABLE bravo_shadow.motivos_acerto ADD COLUMN IF NOT EXISTS inativado_em timestamptz;

-- The trusted application backend enforces administrator capabilities and
-- writes audit events transactionally. Do not grant access to public clients.
GRANT SELECT (id, nome, inativado_em, version, updated_at),
      UPDATE (nome, inativado_em, version, updated_at)
ON bravo_shadow.categorias, bravo_shadow.motivos_acerto
TO bravo_shadow_auth_preview;

DROP POLICY IF EXISTS bravo_catalog_update_authorized_backend ON bravo_shadow.categorias;
CREATE POLICY bravo_catalog_update_authorized_backend
ON bravo_shadow.categorias FOR UPDATE TO bravo_shadow_auth_preview
USING (true) WITH CHECK (true);

DROP POLICY IF EXISTS bravo_catalog_update_authorized_backend ON bravo_shadow.motivos_acerto;
CREATE POLICY bravo_catalog_update_authorized_backend
ON bravo_shadow.motivos_acerto FOR UPDATE TO bravo_shadow_auth_preview
USING (true) WITH CHECK (true);

-- DELETE is deliberately not expanded here: the release must separately
-- verify the deployed role and reference protection before enabling deletion.
COMMIT;
