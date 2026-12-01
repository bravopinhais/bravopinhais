-- PROPOSTA PARA HOMOLOGAÇÃO DESCARTÁVEL. Não executar automaticamente em produção.
-- Confirmar a identidade efetiva da conexão da API antes de qualquer adoção.
-- Pré-requisito: role de grupo restrita, RLS ativa e leitura autorizada já existente.
BEGIN;
GRANT INSERT (id, pasta, categoria_id, titulo, nome_arquivo, arquivo_compactado_gzip)
    ON bravo_shadow.documentos TO bravo_shadow_auth_preview;
GRANT UPDATE (pasta, categoria_id, titulo, nome_arquivo, arquivo_compactado_gzip,
    updated_at, version)
    ON bravo_shadow.documentos TO bravo_shadow_auth_preview;
CREATE POLICY bravo_preview_document_insert ON bravo_shadow.documentos
    FOR INSERT TO bravo_shadow_auth_preview
    WITH CHECK (id ~ '^doc_shadow_[0-9a-f]{32}$');
CREATE POLICY bravo_preview_document_update ON bravo_shadow.documentos
    FOR UPDATE TO bravo_shadow_auth_preview
    USING (true) WITH CHECK (true);
CREATE POLICY bravo_preview_document_write_audit ON bravo_shadow.audit_events
    FOR INSERT TO bravo_shadow_auth_preview
    WITH CHECK (
        entity_type = 'documento'
        AND action IN ('documentos:create', 'documentos:update')
        AND outcome = 'success'
        AND nullif(btrim(entity_id), '') is not null
        AND nullif(btrim(actor_subject), '') is not null
        AND nullif(btrim(request_id), '') is not null
    );
-- Preservar políticas existentes de leitura e auditoria de consultas.
-- Nenhum novo acesso para PUBLIC, anon, authenticated ou service_role.
-- Não conceder DELETE, TRUNCATE ou publicação de arquivos.
-- O papel compartilhado é restrito à API; autorização individual permanece na API.
-- A atomicidade da auditoria depende do contrato transacional da aplicação.
-- Testar cadastro, edição de metadados sem tocar no conteúdo, substituição,
-- rollback da auditoria, FK de categoria e negação de exclusão/acesso público.
ROLLBACK;
