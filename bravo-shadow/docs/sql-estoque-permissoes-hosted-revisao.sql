-- PROPOSTA: apenas homologação descartável; não aplicar automaticamente em produção.
-- Pré-requisito: confirmar role efetiva, RLS e schema migrado.
-- Autorização individual continua na API autenticada, não no papel compartilhado.
begin;
grant select (fornecedor, origem, senha_cadeado, version)
    on bravo_shadow.estoque to bravo_shadow_auth_preview;
grant insert (id, item, quantidade, minimo, maximo, etiqueta, foto_nome,
    foto_compactada_gzip, marca, linha, fabricante, data_cadastro, setor,
    unidade, valor_unitario, status, cor, foto_path, fornecedor, origem, senha_cadeado)
    on bravo_shadow.estoque to bravo_shadow_auth_preview;
grant update (item, quantidade, minimo, maximo, etiqueta, foto_nome,
    foto_compactada_gzip, marca, linha, fabricante, data_cadastro, setor,
    unidade, valor_unitario, status, cor, foto_path, fornecedor, origem,
    senha_cadeado, updated_at, version)
    on bravo_shadow.estoque to bravo_shadow_auth_preview;
create policy bravo_preview_stock_insert on bravo_shadow.estoque
    for insert to bravo_shadow_auth_preview
    with check (id ~ '^est_shadow_[0-9a-f]{32}$');
create policy bravo_preview_stock_update on bravo_shadow.estoque
    for update to bravo_shadow_auth_preview using (true) with check (true);
create policy bravo_preview_stock_audit on bravo_shadow.audit_events
    for insert to bravo_shadow_auth_preview
    with check (
        entity_type = 'estoque'
        and action in ('estoque:create', 'estoque:update', 'estoque:quantity_update')
        and outcome = 'success'
        and nullif(btrim(entity_id), '') is not null
        and nullif(btrim(actor_subject), '') is not null
        and nullif(btrim(request_id), '') is not null
    );
-- Deliberadamente não habilita exclusão ou movimentação.
-- A role compartilhada não impõe auditoria atômica por si: a API faz isso.
-- Validar rollback, RLS e privilégios antes de qualquer adoção.
rollback;
