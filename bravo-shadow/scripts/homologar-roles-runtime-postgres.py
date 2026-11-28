from __future__ import annotations

import os

import psycopg
from psycopg import errors


DATABASE_URL = os.environ["BRAVO_SHADOW_TEST_DATABASE_URL"]
LOGIN_ROLE = "bravo_shadow_api_login"
LOGIN_PASSWORD = "ci_ephemeral_only_not_a_secret"


def expect_denied(connection: psycopg.Connection, statement: str) -> None:
    try:
        with connection.transaction():
            connection.execute(statement)
    except errors.InsufficientPrivilege:
        return
    raise AssertionError(f"Operação deveria ser negada: {statement}")


def main() -> None:
    with psycopg.connect(DATABASE_URL, autocommit=True) as owner:
        owner.execute(
            f"CREATE ROLE {LOGIN_ROLE} LOGIN PASSWORD '{LOGIN_PASSWORD}'"
        )
        owner.execute(
            f"GRANT bravo_shadow_runtime TO {LOGIN_ROLE} "
            "WITH INHERIT TRUE, SET FALSE"
        )

        attrs = owner.execute(
            """
            SELECT rolsuper, rolcreatedb, rolcreaterole, rolreplication,
                   rolbypassrls, rolcanlogin, rolinherit
              FROM pg_roles WHERE rolname = 'bravo_shadow_runtime'
            """
        ).fetchone()
        assert attrs == (False, False, False, False, False, False, True), attrs

        crud_tables = (
            "formas_monetarias", "plano_contas", "financeiro", "estoque",
            "categorias", "motivos_acerto", "documentos", "moradores",
            "fornecedores", "empregados", "contas_bancarias", "conselheiros",
        )
        expected = {table: ("SELECT", "INSERT", "UPDATE", "DELETE") for table in crud_tables}
        expected.update({
            "acertos_estoque": ("SELECT", "INSERT"),
            "condominio": ("SELECT", "INSERT", "UPDATE"),
            "usuarios": ("SELECT", "INSERT", "UPDATE"),
            "module_settings": ("SELECT", "INSERT", "UPDATE"),
            "audit_events": ("INSERT",),
        })
        for table, allowed in expected.items():
            for privilege in ("SELECT", "INSERT", "UPDATE", "DELETE", "TRUNCATE", "REFERENCES", "TRIGGER"):
                actual = owner.execute(
                    "SELECT has_table_privilege(%s, %s, %s)",
                    ("bravo_shadow_runtime", f"bravo_shadow.{table}", privilege),
                ).fetchone()[0]
                assert actual is (privilege in allowed), (table, privilege, actual)

        for table in ("google_identities", "migration_batches", "pre_import_approval_events"):
            assert owner.execute(
                "SELECT has_table_privilege(%s, %s, 'SELECT')",
                ("bravo_shadow_runtime", f"bravo_shadow.{table}"),
            ).fetchone()[0] is False

        for table in (
            "formas_monetarias", "plano_contas", "financeiro", "estoque",
            "categorias", "motivos_acerto", "documentos", "moradores",
            "fornecedores", "empregados", "contas_bancarias", "conselheiros",
            "acertos_estoque", "condominio", "usuarios", "module_settings",
        ):
            policy = owner.execute(
                """
                SELECT count(*) FROM pg_policies
                 WHERE schemaname = 'bravo_shadow'
                   AND tablename = %s
                   AND policyname = 'bravo_shadow_runtime_access'
                   AND 'bravo_shadow_runtime' = ANY(roles)
                """,
                (table,),
            ).fetchone()[0]
            assert policy == 1, (table, policy)

        audit_policy = owner.execute(
            """
            SELECT count(*) FROM pg_policies
             WHERE schemaname = 'bravo_shadow'
               AND tablename = 'audit_events'
               AND policyname = 'bravo_shadow_runtime_insert'
               AND cmd = 'INSERT'
               AND 'bravo_shadow_runtime' = ANY(roles)
            """
        ).fetchone()[0]
        assert audit_policy == 1

    with psycopg.connect(
        DATABASE_URL, user=LOGIN_ROLE, password=LOGIN_PASSWORD
    ) as runtime:
        identity = runtime.execute(
            "SELECT session_user, current_user, "
            "pg_has_role(current_user, 'bravo_shadow_runtime', 'USAGE'), "
            "pg_has_role(current_user, 'bravo_shadow_runtime', 'SET')"
        ).fetchone()
        assert identity == (LOGIN_ROLE, LOGIN_ROLE, True, False), identity

        # Exercita o fluxo real de configuração: lock, upsert e auditoria
        # append-only na mesma transação e pela mesma identidade de runtime.
        runtime.execute(
            "INSERT INTO bravo_shadow.module_settings (module_key, enabled) "
            "VALUES ('ci_runtime_atomicity', true)"
        )
        runtime.execute(
            """
            INSERT INTO bravo_shadow.audit_events (
                event_id, occurred_at, actor_subject, action, entity_type,
                entity_id, outcome, request_id
            ) VALUES (
                'evt_ci_runtime_commit', now(), 'ci-synthetic-subject',
                'configuracoes:alterar_modulo', 'modulo',
                'ci_runtime_atomicity', 'success', 'req_ci_commit'
            )
            """
        )
        try:
            with runtime.transaction():
                runtime.execute(
                    "INSERT INTO bravo_shadow.module_settings (module_key, enabled) "
                    "VALUES ('ci_runtime_rollback', false)"
                )
                runtime.execute(
                    """
                    INSERT INTO bravo_shadow.audit_events (
                        event_id, occurred_at, actor_subject, action, entity_type,
                        entity_id, outcome, request_id
                    ) VALUES (
                        'evt_ci_runtime_rollback', now(), 'ci-synthetic-subject',
                        'configuracoes:alterar_modulo', 'modulo',
                        'ci_runtime_rollback', 'success', 'req_ci_rollback'
                    )
                    """
                )
                raise RuntimeError("rollback sintético intencional")
        except RuntimeError as exc:
            assert str(exc) == "rollback sintético intencional"

        # O papel não pode alterar/excluir o histórico append-only,
        # truncar histórico de estoque, nem consultar tabelas internas.
        expect_denied(runtime, "UPDATE bravo_shadow.audit_events SET action = 'tamper'")
        expect_denied(runtime, "DELETE FROM bravo_shadow.audit_events")
        expect_denied(runtime, "SELECT * FROM bravo_shadow.audit_events")
        expect_denied(runtime, "TRUNCATE bravo_shadow.acertos_estoque")
        expect_denied(runtime, "DELETE FROM bravo_shadow.acertos_estoque")
        expect_denied(runtime, "SELECT * FROM bravo_shadow.google_identities")
        expect_denied(runtime, "SELECT * FROM bravo_shadow.migration_batches")
        expect_denied(runtime, "SELECT * FROM bravo_shadow.pre_import_approval_events")
        expect_denied(runtime, "CREATE TABLE bravo_shadow.runtime_ddl_must_fail(id integer)")
        expect_denied(runtime, "SET ROLE bravo_shadow_runtime")

    with psycopg.connect(DATABASE_URL) as owner:
        committed = owner.execute(
            "SELECT enabled FROM bravo_shadow.module_settings "
            "WHERE module_key = 'ci_runtime_atomicity'"
        ).fetchone()
        committed_event = owner.execute(
            "SELECT count(*) FROM bravo_shadow.audit_events "
            "WHERE event_id = 'evt_ci_runtime_commit'"
        ).fetchone()[0]
        rolled_back = owner.execute(
            "SELECT count(*) FROM bravo_shadow.module_settings "
            "WHERE module_key = 'ci_runtime_rollback'"
        ).fetchone()[0]
        rolled_back_event = owner.execute(
            "SELECT count(*) FROM bravo_shadow.audit_events "
            "WHERE event_id = 'evt_ci_runtime_rollback'"
        ).fetchone()[0]
        assert committed == (True,)
        assert committed_event == 1
        assert rolled_back == 0
        assert rolled_back_event == 0
        owner.execute("DELETE FROM bravo_shadow.module_settings WHERE module_key = 'ci_runtime_atomicity'")
        owner.execute("DELETE FROM bravo_shadow.audit_events WHERE event_id = 'evt_ci_runtime_commit'")
        owner.execute(f"DROP ROLE {LOGIN_ROLE}")
    print("Homologação de grants, sessão LOGIN, RLS e atomicidade runtime concluída em PostgreSQL CI descartável.")


if __name__ == "__main__":
    main()
