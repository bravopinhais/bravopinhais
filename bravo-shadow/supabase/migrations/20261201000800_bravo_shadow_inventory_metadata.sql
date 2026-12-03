-- Additive inventory metadata; preserve values already imported.
-- Lock code is deliberately not added to the public API or export surfaces.
begin;
alter table bravo_shadow.estoque
    add column if not exists fornecedor text not null default '',
    add column if not exists origem text not null default '',
    add column if not exists senha_cadeado text not null default '';
revoke all (fornecedor, origem, senha_cadeado) on bravo_shadow.estoque from public, anon, authenticated, service_role;
commit;
