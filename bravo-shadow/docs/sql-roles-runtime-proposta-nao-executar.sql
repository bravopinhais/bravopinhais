-- PROPOSTA DE HOMOLOGAÇÃO LOCAL — NÃO É MIGRATION.
-- NÃO EXECUTAR no Supabase hospedado, produção ou banco compartilhado.
-- Preparado para PostgreSQL descartável após aplicar os sete DDLs base.
-- Não cria usuário LOGIN nem senha; não contém credenciais.
-- A role de grupo abaixo deve ser testada com uma sessão LOGIN independente.
-- Pré-requisitos: roles anon, authenticated e service_role existentes;
-- schema/tabelas bravo_shadow criados pelo conjunto de DDLs versionados.

BEGIN;

DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_catalog.pg_roles WHERE rolname = 'bravo_shadow_runtime') THEN
        EXECUTE 'CREATE ROLE bravo_shadow_runtime NOLOGIN INHERIT NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS';
    END IF;
END
$$;

-- Falhar fechado se a role preexistente tiver atributos privilegiados.
DO $$
DECLARE
    r record;
BEGIN
    SELECT rolsuper, rolcreatedb, rolcreaterole, rolreplication, rolbypassrls, rolcanlogin, rolinherit
      INTO r
      FROM pg_catalog.pg_roles
     WHERE rolname = 'bravo_shadow_runtime';
    IF r.rolsuper OR r.rolcreatedb OR r.rolcreaterole OR r.rolreplication
       OR r.rolbypassrls OR r.rolcanlogin OR NOT r.rolinherit THEN
        RAISE EXCEPTION 'bravo_shadow_runtime possui atributos incompatíveis';
    END IF;
END
$$;

REVOKE ALL ON SCHEMA bravo_shadow FROM PUBLIC, anon, authenticated, service_role;
REVOKE ALL ON ALL TABLES IN SCHEMA bravo_shadow FROM PUBLIC, anon, authenticated, service_role;
REVOKE ALL ON ALL TABLES IN SCHEMA bravo_shadow FROM bravo_shadow_runtime;
GRANT USAGE ON SCHEMA bravo_shadow TO bravo_shadow_runtime;

-- Domínio: CRUD somente nos repositórios que atualmente implementam CRUD.
GRANT SELECT, INSERT, UPDATE, DELETE ON TABLE
    bravo_shadow.formas_monetarias,
    bravo_shadow.plano_contas,
    bravo_shadow.financeiro,
    bravo_shadow.estoque,
    bravo_shadow.categorias,
    bravo_shadow.motivos_acerto,
    bravo_shadow.documentos,
    bravo_shadow.moradores,
    bravo_shadow.fornecedores,
    bravo_shadow.empregados,
    bravo_shadow.contas_bancarias,
    bravo_shadow.conselheiros
TO bravo_shadow_runtime;

-- Exceções deliberadas: histórico append-only e tabelas sem DELETE no adapter.
GRANT SELECT, INSERT ON TABLE bravo_shadow.acertos_estoque TO bravo_shadow_runtime;
GRANT SELECT, INSERT, UPDATE ON TABLE
    bravo_shadow.condominio,
    bravo_shadow.usuarios,
    bravo_shadow.module_settings
TO bravo_shadow_runtime;
GRANT INSERT ON TABLE bravo_shadow.audit_events TO bravo_shadow_runtime;

-- Nenhum acesso concedido ao runtime para identidade Google ou subsistemas
-- de preparação/revisão/importação. Permanecem sem policy e sem GRANT.

DROP POLICY IF EXISTS bravo_shadow_runtime_access ON bravo_shadow.formas_monetarias;
CREATE POLICY bravo_shadow_runtime_access ON bravo_shadow.formas_monetarias
    FOR ALL TO bravo_shadow_runtime
    USING (true) WITH CHECK (true);

DROP POLICY IF EXISTS bravo_shadow_runtime_access ON bravo_shadow.plano_contas;
CREATE POLICY bravo_shadow_runtime_access ON bravo_shadow.plano_contas
    FOR ALL TO bravo_shadow_runtime
    USING (true) WITH CHECK (true);

DROP POLICY IF EXISTS bravo_shadow_runtime_access ON bravo_shadow.financeiro;
CREATE POLICY bravo_shadow_runtime_access ON bravo_shadow.financeiro
    FOR ALL TO bravo_shadow_runtime
    USING (true) WITH CHECK (true);

DROP POLICY IF EXISTS bravo_shadow_runtime_access ON bravo_shadow.estoque;
CREATE POLICY bravo_shadow_runtime_access ON bravo_shadow.estoque
    FOR ALL TO bravo_shadow_runtime
    USING (true) WITH CHECK (true);

DROP POLICY IF EXISTS bravo_shadow_runtime_access ON bravo_shadow.categorias;
CREATE POLICY bravo_shadow_runtime_access ON bravo_shadow.categorias
    FOR ALL TO bravo_shadow_runtime
    USING (true) WITH CHECK (true);

DROP POLICY IF EXISTS bravo_shadow_runtime_access ON bravo_shadow.motivos_acerto;
CREATE POLICY bravo_shadow_runtime_access ON bravo_shadow.motivos_acerto
    FOR ALL TO bravo_shadow_runtime
    USING (true) WITH CHECK (true);

DROP POLICY IF EXISTS bravo_shadow_runtime_access ON bravo_shadow.documentos;
CREATE POLICY bravo_shadow_runtime_access ON bravo_shadow.documentos
    FOR ALL TO bravo_shadow_runtime
    USING (true) WITH CHECK (true);

DROP POLICY IF EXISTS bravo_shadow_runtime_access ON bravo_shadow.moradores;
CREATE POLICY bravo_shadow_runtime_access ON bravo_shadow.moradores
    FOR ALL TO bravo_shadow_runtime
    USING (true) WITH CHECK (true);

DROP POLICY IF EXISTS bravo_shadow_runtime_access ON bravo_shadow.fornecedores;
CREATE POLICY bravo_shadow_runtime_access ON bravo_shadow.fornecedores
    FOR ALL TO bravo_shadow_runtime
    USING (true) WITH CHECK (true);

DROP POLICY IF EXISTS bravo_shadow_runtime_access ON bravo_shadow.empregados;
CREATE POLICY bravo_shadow_runtime_access ON bravo_shadow.empregados
    FOR ALL TO bravo_shadow_runtime
    USING (true) WITH CHECK (true);

DROP POLICY IF EXISTS bravo_shadow_runtime_access ON bravo_shadow.contas_bancarias;
CREATE POLICY bravo_shadow_runtime_access ON bravo_shadow.contas_bancarias
    FOR ALL TO bravo_shadow_runtime
    USING (true) WITH CHECK (true);

DROP POLICY IF EXISTS bravo_shadow_runtime_access ON bravo_shadow.conselheiros;
CREATE POLICY bravo_shadow_runtime_access ON bravo_shadow.conselheiros
    FOR ALL TO bravo_shadow_runtime
    USING (true) WITH CHECK (true);

DROP POLICY IF EXISTS bravo_shadow_runtime_access ON bravo_shadow.acertos_estoque;
CREATE POLICY bravo_shadow_runtime_access ON bravo_shadow.acertos_estoque
    FOR ALL TO bravo_shadow_runtime
    USING (true) WITH CHECK (true);

DROP POLICY IF EXISTS bravo_shadow_runtime_access ON bravo_shadow.condominio;
CREATE POLICY bravo_shadow_runtime_access ON bravo_shadow.condominio
    FOR ALL TO bravo_shadow_runtime
    USING (true) WITH CHECK (true);

DROP POLICY IF EXISTS bravo_shadow_runtime_access ON bravo_shadow.usuarios;
CREATE POLICY bravo_shadow_runtime_access ON bravo_shadow.usuarios
    FOR ALL TO bravo_shadow_runtime
    USING (true) WITH CHECK (true);

DROP POLICY IF EXISTS bravo_shadow_runtime_access ON bravo_shadow.module_settings;
CREATE POLICY bravo_shadow_runtime_access ON bravo_shadow.module_settings
    FOR ALL TO bravo_shadow_runtime
    USING (true) WITH CHECK (true);

DROP POLICY IF EXISTS bravo_shadow_runtime_insert ON bravo_shadow.audit_events;
CREATE POLICY bravo_shadow_runtime_insert ON bravo_shadow.audit_events
    FOR INSERT TO bravo_shadow_runtime
    WITH CHECK (true);

-- Nenhuma policy para google_identities, tabelas migration_* ou
-- pre_import_approval_events. RLS permanece fechada para a role runtime.

COMMIT;

-- Provisionamento de identidade LOGIN é deliberadamente externo a este arquivo.
-- Depois de criar um login dedicado e guardar sua senha em cofre/secret manager,
-- a associação deve ser testada em sessão independente, por exemplo:
-- GRANT bravo_shadow_runtime TO bravo_shadow_api_login
--     WITH INHERIT TRUE, SET FALSE;
--
-- Não configurar owner/migrator como BRAVO_DATABASE_URL.
-- Não conceder membership em postgres, service_role ou roles administrativas.
-- Validar em banco descartável: session_user/current_user, membership,
-- CRUD permitido/negado, RLS, LOCK TABLE, FKs, TRUNCATE e DDL.
-- O resultado desta proposta não habilita PostgreSQL no Render nem autoriza
-- aplicar qualquer migration no Supabase hospedado.
