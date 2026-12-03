-- PROPOSTA DE HOMOLOGAÇÃO: executar somente em PostgreSQL descartável.
-- Confirmar identidade real do papel da API antes de qualquer adoção.
-- ROLLBACK intencional. Nenhum DML em registros de moradores.
BEGIN;
GRANT SELECT (condicao, proprietario_nome, proprietario_tel, version)
    ON bravo_shadow.moradores TO bravo_shadow_auth_preview;
GRANT INSERT (id, bloco, apartamento, nome, email, telefone, cpf, pet_nome,
    vaga_garagem, condicao, proprietario_nome, proprietario_tel)
    ON bravo_shadow.moradores TO bravo_shadow_auth_preview;
GRANT UPDATE (bloco, apartamento, nome, email, telefone, cpf, pet_nome,
    vaga_garagem, condicao, proprietario_nome, proprietario_tel, updated_at, version)
    ON bravo_shadow.moradores TO bravo_shadow_auth_preview;
CREATE POLICY bravo_preview_resident_insert ON bravo_shadow.moradores
    FOR INSERT TO bravo_shadow_auth_preview
    WITH CHECK (id ~ '^mor_shadow_[0-9a-f]{32}$');
CREATE POLICY bravo_preview_resident_update ON bravo_shadow.moradores
    FOR UPDATE TO bravo_shadow_auth_preview USING (true) WITH CHECK (true);
CREATE POLICY bravo_preview_resident_write_audit ON bravo_shadow.audit_events
    FOR INSERT TO bravo_shadow_auth_preview WITH CHECK (
        entity_type = 'morador'
        AND action IN ('moradores:create', 'moradores:update')
        AND outcome = 'success'
        AND nullif(btrim(entity_id), '') IS NOT NULL
        AND nullif(btrim(actor_subject), '') IS NOT NULL
        AND nullif(btrim(request_id), '') IS NOT NULL
    );
-- Sem DELETE, sem TRUNCATE, sem novos grants para anon/authenticated.
-- A autorização individual e a auditoria atômica são responsabilidades da API.
-- Importação em lote permanece desativada: testar lock e rollback com a role real.
-- Não ativar exclusão física sem política de retenção aprovada.
ROLLBACK;
