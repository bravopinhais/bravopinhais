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

-- Permit only the new audited catalog operations, without broad audit access.
DROP POLICY IF EXISTS bravo_catalog_write_audit ON bravo_shadow.audit_events;
CREATE POLICY bravo_catalog_write_audit ON bravo_shadow.audit_events
FOR INSERT TO bravo_shadow_auth_preview
WITH CHECK (
    (
        (entity_type = 'categoria' AND action IN ('categorias:update', 'categorias:deactivate', 'categorias:reactivate', 'categorias:delete'))
        OR
        (entity_type = 'motivo_estoque' AND action IN ('motivos_estoque:update', 'motivos_estoque:deactivate', 'motivos_estoque:reactivate', 'motivos_estoque:delete'))
    )
    AND outcome = 'success'
    AND nullif(btrim(entity_id), '') IS NOT NULL
    AND nullif(btrim(actor_subject), '') IS NOT NULL
    AND nullif(btrim(request_id), '') IS NOT NULL
);

-- Delete only inactive catalogs; existing foreign keys still reject referenced rows.
-- This is defense in depth: the API must also authorize and audit the operation.
GRANT DELETE ON bravo_shadow.categorias, bravo_shadow.motivos_acerto TO bravo_shadow_auth_preview;
DROP POLICY IF EXISTS bravo_catalog_delete_inactive ON bravo_shadow.categorias;
CREATE POLICY bravo_catalog_delete_inactive ON bravo_shadow.categorias
FOR DELETE TO bravo_shadow_auth_preview USING (inativado_em IS NOT NULL);
DROP POLICY IF EXISTS bravo_catalog_delete_inactive ON bravo_shadow.motivos_acerto;
CREATE POLICY bravo_catalog_delete_inactive ON bravo_shadow.motivos_acerto
FOR DELETE TO bravo_shadow_auth_preview USING (inativado_em IS NOT NULL);
COMMIT;
