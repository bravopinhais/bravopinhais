-- PROPOSTA PARA HOMOLOGAÇÃO DESCARTÁVEL. Não executar automaticamente em produção.
-- Pré-requisito: confirmar a role efetiva da API e aplicar em ambiente de teste
-- os quatro campos do roteiro sql-financeiro-metadados-revisao.sql.
-- O roteiro de metadados tem ROLLBACK intencional; sua adoção deve ser separadamente aprovada.
BEGIN;
GRANT SELECT (competencia, vencimento, liquidacao, situacao)
    ON bravo_shadow.financeiro TO bravo_shadow_auth_preview;
GRANT INSERT (id, tipo, plano_conta_id, historico, valor,
    competencia, vencimento, liquidacao, situacao)
    ON bravo_shadow.financeiro TO bravo_shadow_auth_preview;
GRANT UPDATE (tipo, plano_conta_id, historico, valor,
    competencia, vencimento, liquidacao, situacao, updated_at, version)
    ON bravo_shadow.financeiro TO bravo_shadow_auth_preview;
CREATE POLICY bravo_preview_finance_insert ON bravo_shadow.financeiro
    FOR INSERT TO bravo_shadow_auth_preview
    WITH CHECK (id ~ '^fin_shadow_[0-9a-f]{32}$');
CREATE POLICY bravo_preview_finance_update ON bravo_shadow.financeiro
    FOR UPDATE TO bravo_shadow_auth_preview
    USING (true) WITH CHECK (true);
CREATE POLICY bravo_preview_finance_write_audit ON bravo_shadow.audit_events
    FOR INSERT TO bravo_shadow_auth_preview WITH CHECK (
        entity_type = 'financeiro'
        AND action IN ('financeiro:create', 'financeiro:update')
        AND outcome = 'success'
        AND nullif(btrim(entity_id), '') IS NOT NULL
        AND nullif(btrim(actor_subject), '') IS NOT NULL
        AND nullif(btrim(request_id), '') IS NOT NULL
    );
-- Não conceder DELETE/TRUNCATE: preferir cancelamento com histórico.
-- A interface e a API devem bloquear exclusão física antes da liberação.
-- Não conceder privilégios a anon, authenticated ou service_role.
-- A role compartilhada não substitui autorização individual da API.
-- Homologar CAS/versionamento, FK de plano de contas, rollback da auditoria,
-- valores Decimal, RLS, ausência de DELETE e preservação de registros legados.
ROLLBACK;
