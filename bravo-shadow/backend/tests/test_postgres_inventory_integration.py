"""Integração real de movimentos de estoque (PostgreSQL descartável)."""
from __future__ import annotations

import os
from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal
from pathlib import Path
from threading import Barrier
from urllib.parse import urlparse
from uuid import uuid4

import psycopg
import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient

from app.core.authentication import get_current_principal
from app.core.authorization import AuthenticatedPrincipal
from app.main import create_app

from app.core.postgres_inventory import PostgresAcertosEstoqueRepository
from app.core.audit import AuditEvent
from app.core.postgres_audit import PostgresAuditSink
from app.modules.acertos_estoque.schemas import Acerto
from app.core.postgres_inventory import PostgresEstoqueRepository
from app.modules.estoque.schemas import EstoqueItem


DATABASE_URL = os.getenv("BRAVO_SHADOW_TEST_DATABASE_URL")


def _guard_test_database(url: str) -> None:
    if os.getenv("BRAVO_SHADOW_ALLOW_DESTRUCTIVE_TEST_DATABASE") != "1":
        raise RuntimeError(
            "Integração destrutiva bloqueada: defina "
            "BRAVO_SHADOW_ALLOW_DESTRUCTIVE_TEST_DATABASE=1 apenas para "
            "o banco descartável dedicado."
        )
    parsed = urlparse(url)
    if parsed.scheme not in {"postgres", "postgresql"}:
        raise RuntimeError("A URL de integração precisa usar PostgreSQL.")
    if parsed.hostname not in {"localhost", "127.0.0.1", "::1"}:
        raise RuntimeError("Os testes só podem conectar a PostgreSQL local/descartável.")
    if parsed.path.lstrip("/") != "bravo_shadow_test":
        raise RuntimeError(
            "BRAVO_SHADOW_TEST_DATABASE_URL precisa apontar exatamente para "
            "o banco descartável bravo_shadow_test."
        )


@pytest.fixture
def postgres_inventory_database():
    if not DATABASE_URL:
        pytest.skip("PostgreSQL real não configurado; integração opt-in.")

    _guard_test_database(DATABASE_URL)
    migration_dir = Path(__file__).resolve().parents[2] / "supabase" / "migrations"
    migrations = sorted(migration_dir.glob("*.sql"))
    if len(migrations) != 14:
        raise RuntimeError(f"Esperadas 14 migrations versionadas; encontradas {len(migrations)}.")

    # Os papéis padrão e o schema são preparados somente no banco local
    # descartável. Reaplicar todas as migrations recria também audit_events,
    # removida pelo DROP SCHEMA, para testar o contrato real de auditoria.
    with psycopg.connect(DATABASE_URL, autocommit=True) as connection:
        for role in ("anon", "authenticated", "service_role"):
            exists = connection.execute(
                "SELECT 1 FROM pg_roles WHERE rolname = %s", (role,)
            ).fetchone()
            if exists is None:
                connection.execute(f'CREATE ROLE "{role}" NOLOGIN')
        connection.execute("DROP SCHEMA IF EXISTS bravo_shadow CASCADE")
        for migration in migrations:
            connection.execute(migration.read_text(encoding="utf-8"), prepare=False)

    try:
        yield DATABASE_URL
    finally:
        with psycopg.connect(DATABASE_URL, autocommit=True) as connection:
            connection.execute("DROP SCHEMA IF EXISTS bravo_shadow CASCADE")


def _repository(database_url: str) -> PostgresAcertosEstoqueRepository:
    return PostgresAcertosEstoqueRepository(lambda: psycopg.connect(database_url))


def _audit_sink(database_url: str) -> PostgresAuditSink:
    return PostgresAuditSink(lambda: psycopg.connect(database_url))


def _audit_event(movement: Acerto) -> AuditEvent:
    return AuditEvent(
        actor_subject="synthetic-google-subject",
        action="acertos_estoque:create",
        entity_type="acerto_estoque",
        entity_id=movement.id,
        outcome="success",
        request_id=f"request-{movement.id}",
    )


def _insert_product(database_url: str, product_id: str, quantity: int) -> None:
    with psycopg.connect(database_url) as connection:
        connection.execute(
            """
            INSERT INTO bravo_shadow.estoque (id, item, quantidade, minimo, maximo)
            VALUES (%s, %s, %s, 0, 100)
            """,
            (product_id, "Item sintético de integração", quantity),
        )


def _movement(product_id: str, movement_id: str, quantity: int) -> Acerto:
    return Acerto(
        id=movement_id,
        data="2026-11-27T12:00:00-03:00",
        tipo="Saída",
        produtoId=product_id,
        quantidade=quantity,
        motivo="Teste sintético de concorrência",
    )


def test_real_postgres_rolls_back_balance_when_history_insert_fails(postgres_inventory_database):
    database_url = postgres_inventory_database
    product_id = f"stock-{uuid4().hex}"
    _insert_product(database_url, product_id, 10)

    with psycopg.connect(database_url, autocommit=True) as connection:
        connection.execute(
            """
            CREATE FUNCTION bravo_shadow.reject_stock_history() RETURNS trigger
            LANGUAGE plpgsql AS $$
            BEGIN
                RAISE EXCEPTION 'forced stock history failure';
            END;
            $$
            """
        )
        connection.execute(
            f"""
            CREATE TRIGGER reject_stock_history_{uuid4().hex[:12]}
            BEFORE INSERT ON bravo_shadow.acertos_estoque
            FOR EACH ROW EXECUTE FUNCTION bravo_shadow.reject_stock_history()
            """
        )
        trigger_name = connection.execute(
            """
            SELECT tgname FROM pg_trigger
            WHERE tgrelid = 'bravo_shadow.acertos_estoque'::regclass
              AND NOT tgisinternal
            ORDER BY oid DESC LIMIT 1
            """
        ).fetchone()[0]

    try:
        with pytest.raises(psycopg.Error, match="forced stock history failure"):
            _repository(database_url).register_movement(
                product_id=product_id,
                movement=_movement(product_id, f"movement-{uuid4().hex}", 3),
                delta=-3,
            )

        with psycopg.connect(database_url) as connection:
            balance = connection.execute(
                "SELECT quantidade FROM bravo_shadow.estoque WHERE id = %s",
                (product_id,),
            ).fetchone()[0]
            history_count = connection.execute(
                "SELECT count(*) FROM bravo_shadow.acertos_estoque WHERE produto_id = %s",
                (product_id,),
            ).fetchone()[0]

        assert balance == 10
        assert history_count == 0
    finally:
        with psycopg.connect(database_url, autocommit=True) as connection:
            connection.execute(
                f'DROP TRIGGER IF EXISTS "{trigger_name}" ON bravo_shadow.acertos_estoque'
            )
            connection.execute(
                "DROP FUNCTION IF EXISTS bravo_shadow.reject_stock_history()"
            )


def test_real_postgres_serializes_concurrent_stock_exits_without_negative_balance(
    postgres_inventory_database,
):
    database_url = postgres_inventory_database
    product_id = f"stock-{uuid4().hex}"
    _insert_product(database_url, product_id, 5)
    barrier = Barrier(2)

    def withdraw(index: int) -> str:
        movement = _movement(product_id, f"movement-{uuid4().hex}", 4)
        barrier.wait(timeout=10)
        try:
            _repository(database_url).register_movement_audited(
                product_id=product_id,
                movement=movement,
                delta=-4,
                event=_audit_event(movement),
                audit_sink=_audit_sink(database_url),
            )
            return "committed"
        except HTTPException as error:
            if error.status_code != 409:
                raise
            return "insufficient_stock"

    with ThreadPoolExecutor(max_workers=2) as pool:
        outcomes = list(pool.map(withdraw, (1, 2)))

    assert outcomes.count("committed") == 1
    assert outcomes.count("insufficient_stock") == 1

    with psycopg.connect(database_url) as connection:
        balance = connection.execute(
            "SELECT quantidade FROM bravo_shadow.estoque WHERE id = %s",
            (product_id,),
        ).fetchone()[0]
        history = connection.execute(
            """
            SELECT count(*), coalesce(sum(quantidade), 0)
            FROM bravo_shadow.acertos_estoque
            WHERE produto_id = %s AND tipo = 'Saída'
            """,
            (product_id,),
        ).fetchone()
        audit_count = connection.execute(
            "SELECT count(*) FROM bravo_shadow.audit_events WHERE entity_type = 'acerto_estoque' AND entity_id IN "
            "(SELECT id FROM bravo_shadow.acertos_estoque WHERE produto_id = %s)",
            (product_id,),
        ).fetchone()[0]

    assert balance == 1
    assert history == (1, 4)
    assert audit_count == 1



def test_real_postgres_serializes_product_edit_with_movement(postgres_inventory_database):
    database_url = postgres_inventory_database
    product_id = f"stock-{uuid4().hex}"
    _insert_product(database_url, product_id, 5)
    barrier = Barrier(2)

    edited_item = EstoqueItem(
        id=product_id,
        item="Produto sintético editado",
        quantidade=8,
        minimo=0,
        maximo=100,
        etiqueta="",
        fotoNome="",
        fotoCompactadaGzip="",
        marca="Marca teste",
        linha="Linha teste",
        fabricante="Fabricante teste",
        dataCadastro="",
    )

    def edit_product() -> str:
        barrier.wait(timeout=10)
        try:
            PostgresEstoqueRepository(
                lambda: psycopg.connect(database_url)
            ).replace(product_id, edited_item)
            return "edited"
        except HTTPException as error:
            if error.status_code != 409:
                raise
            return "edit_rejected_after_movement"

    def register_movement() -> str:
        barrier.wait(timeout=10)
        movement = _movement(product_id, f"movement-{uuid4().hex}", 2)
        PostgresAcertosEstoqueRepository(
            lambda: psycopg.connect(database_url)
        ).register_movement(
            product_id=product_id,
            movement=movement,
            delta=-2,
        )
        return "movement_committed"

    with ThreadPoolExecutor(max_workers=2) as pool:
        edit_future = pool.submit(edit_product)
        movement_future = pool.submit(register_movement)
        edit_outcome = edit_future.result(timeout=20)
        movement_outcome = movement_future.result(timeout=20)

    assert movement_outcome == "movement_committed"
    assert edit_outcome in {"edited", "edit_rejected_after_movement"}

    with psycopg.connect(database_url) as connection:
        product = connection.execute(
            "SELECT quantidade, item, marca FROM bravo_shadow.estoque WHERE id = %s",
            (product_id,),
        ).fetchone()
        history = connection.execute(
            "SELECT count(*), coalesce(sum(quantidade), 0) "
            "FROM bravo_shadow.acertos_estoque WHERE produto_id = %s",
            (product_id,),
        ).fetchone()

    assert history == (1, 2)
    if edit_outcome == "edited":
        assert product == (6, "Produto sintético editado", "Marca teste")
    else:
        assert product == (3, "Item sintético de integração", "")


@pytest.mark.parametrize(
    "relationship",
    ["document_category", "stock_product", "stock_reason", "financial_account"],
)
def test_real_postgres_restricts_deletion_of_referenced_parent(
    postgres_inventory_database, relationship
):
    """FK RESTRICT deve bloquear exclusão e preservar pai e filho."""
    database_url = postgres_inventory_database
    suffix = uuid4().hex
    parent_id = f"parent-{suffix}"
    child_id = f"child-{suffix}"

    with psycopg.connect(database_url) as connection:
        if relationship == "document_category":
            connection.execute(
                "INSERT INTO bravo_shadow.categorias (id, nome) VALUES (%s, %s)",
                (parent_id, "Categoria sintética"),
            )
            connection.execute(
                """
                INSERT INTO bravo_shadow.documentos
                    (id, titulo, nome_arquivo, arquivo_compactado_gzip, categoria_id)
                VALUES (%s, %s, %s, %s, %s)
                """,
                (child_id, "Documento sintético", "teste.txt", "conteudo-sintetico", parent_id),
            )
            delete_sql = "DELETE FROM bravo_shadow.categorias WHERE id = %s"
            parent_table, child_table = "categorias", "documentos"
            child_fk = "categoria_id"
        elif relationship == "stock_product":
            _insert_product(database_url, parent_id, 7)
            connection.execute(
                """
                INSERT INTO bravo_shadow.acertos_estoque
                    (id, data, tipo, produto_id, quantidade, motivo)
                VALUES (%s, now(), 'Saída', %s, 1, %s)
                """,
                (child_id, parent_id, "Motivo sintético"),
            )
            delete_sql = "DELETE FROM bravo_shadow.estoque WHERE id = %s"
            parent_table, child_table = "estoque", "acertos_estoque"
            child_fk = "produto_id"
        elif relationship == "stock_reason":
            connection.execute(
                "INSERT INTO bravo_shadow.motivos_acerto (id, nome) VALUES (%s, %s)",
                (parent_id, "Motivo sintético"),
            )
            _insert_product(database_url, f"product-{suffix}", 7)
            connection.execute(
                """
                INSERT INTO bravo_shadow.acertos_estoque
                    (id, data, tipo, produto_id, quantidade, motivo, motivo_id)
                VALUES (%s, now(), 'Saída', %s, 1, %s, %s)
                """,
                (child_id, f"product-{suffix}", "Motivo sintético", parent_id),
            )
            delete_sql = "DELETE FROM bravo_shadow.motivos_acerto WHERE id = %s"
            parent_table, child_table = "motivos_acerto", "acertos_estoque"
            child_fk = "motivo_id"
        else:
            connection.execute(
                """
                INSERT INTO bravo_shadow.plano_contas (id, codigo, nome, tipo)
                VALUES (%s, %s, %s, 'Despesa')
                """,
                (parent_id, f"TEST-{suffix}", "Conta sintética"),
            )
            connection.execute(
                """
                INSERT INTO bravo_shadow.financeiro
                    (id, tipo, plano_conta_id, historico, valor)
                VALUES (%s, 'Pagar', %s, %s, 10.00)
                """,
                (child_id, parent_id, "Lançamento sintético"),
            )
            delete_sql = "DELETE FROM bravo_shadow.plano_contas WHERE id = %s"
            parent_table, child_table = "plano_contas", "financeiro"
            child_fk = "plano_conta_id"

        # Persistir pai e filho antes da tentativa; o rollback abaixo deve
        # desfazer somente o DELETE rejeitado, não os dados do cenário.
        connection.commit()
        with pytest.raises(psycopg.errors.ForeignKeyViolation) as error:
            connection.execute(delete_sql, (parent_id,))
        assert error.value.sqlstate == "23503"
        connection.rollback()

    with psycopg.connect(database_url) as connection:
        parent_count = connection.execute(
            f"SELECT count(*) FROM bravo_shadow.{parent_table} WHERE id = %s",
            (parent_id,),
        ).fetchone()[0]
        child_count = connection.execute(
            f"SELECT count(*) FROM bravo_shadow.{child_table} WHERE id = %s AND {child_fk} = %s",
            (child_id, parent_id),
        ).fetchone()[0]

    assert parent_count == 1
    assert child_count == 1



def test_real_postgres_rolls_back_balance_and_history_when_audit_insert_fails(
    postgres_inventory_database,
):
    database_url = postgres_inventory_database
    product_id = f"stock-{uuid4().hex}"
    _insert_product(database_url, product_id, 9)
    trigger_name = f"reject_audit_{uuid4().hex[:12]}"

    with psycopg.connect(database_url, autocommit=True) as connection:
        connection.execute(
            """
            CREATE FUNCTION bravo_shadow.reject_inventory_audit() RETURNS trigger
            LANGUAGE plpgsql AS $$
            BEGIN
                RAISE EXCEPTION 'forced inventory audit failure';
            END;
            $$
            """
        )
        connection.execute(
            f'''
            CREATE TRIGGER "{trigger_name}"
            BEFORE INSERT ON bravo_shadow.audit_events
            FOR EACH ROW EXECUTE FUNCTION bravo_shadow.reject_inventory_audit()
            '''
        )

    movement = _movement(product_id, f"movement-{uuid4().hex}", 4)
    try:
        with pytest.raises(psycopg.Error, match="forced inventory audit failure"):
            _repository(database_url).register_movement_audited(
                product_id=product_id,
                movement=movement,
                delta=-4,
                event=_audit_event(movement),
                audit_sink=_audit_sink(database_url),
            )

        with psycopg.connect(database_url) as connection:
            balance = connection.execute(
                "SELECT quantidade FROM bravo_shadow.estoque WHERE id = %s",
                (product_id,),
            ).fetchone()[0]
            history_count = connection.execute(
                "SELECT count(*) FROM bravo_shadow.acertos_estoque WHERE produto_id = %s",
                (product_id,),
            ).fetchone()[0]
            audit_count = connection.execute(
                "SELECT count(*) FROM bravo_shadow.audit_events WHERE entity_id = %s",
                (movement.id,),
            ).fetchone()[0]

        assert balance == 9
        assert history_count == 0
        assert audit_count == 0
    finally:
        with psycopg.connect(database_url, autocommit=True) as connection:
            connection.execute(
                f'DROP TRIGGER IF EXISTS "{trigger_name}" ON bravo_shadow.audit_events'
            )
            connection.execute(
                "DROP FUNCTION IF EXISTS bravo_shadow.reject_inventory_audit()"
            )



def test_real_postgres_stock_crud_commits_each_audit_event(postgres_inventory_database):
    database_url = postgres_inventory_database
    product_id = f"stock-{uuid4().hex}"
    repository = PostgresEstoqueRepository(lambda: psycopg.connect(database_url))
    sink = _audit_sink(database_url)

    item = EstoqueItem(
        id=product_id, item="Produto sintético auditado",
        quantidade=Decimal("2.500"), minimo=0, maximo=10,
    )
    create_event = AuditEvent(
        actor_subject="synthetic-google-subject", action="estoque:create",
        entity_type="estoque", entity_id=product_id, request_id=f"create-{product_id}",
    )
    repository.add_audited(product_id, item, create_event, sink)

    updated = item.model_copy(update={"item": "Produto atualizado", "quantidade": Decimal("2.500")})
    update_event = AuditEvent(
        actor_subject="synthetic-google-subject", action="estoque:update",
        entity_type="estoque", entity_id=product_id, request_id=f"update-{product_id}",
    )
    repository.replace_audited(product_id, updated, update_event, sink)

    delete_event = AuditEvent(
        actor_subject="synthetic-google-subject", action="estoque:delete",
        entity_type="estoque", entity_id=product_id, request_id=f"delete-{product_id}",
    )
    repository.delete_audited(product_id, delete_event, sink)

    with psycopg.connect(database_url) as connection:
        product_count = connection.execute(
            "SELECT count(*) FROM bravo_shadow.estoque WHERE id = %s",
            (product_id,),
        ).fetchone()[0]
        audit_actions = connection.execute(
            "SELECT action FROM bravo_shadow.audit_events WHERE entity_id = %s ORDER BY action",
            (product_id,),
        ).fetchall()

    assert product_count == 0
    assert audit_actions == [("estoque:create",), ("estoque:delete",), ("estoque:update",)]



def test_http_api_persists_stock_and_movement_with_atomic_audit(postgres_inventory_database):
    """Exercita HTTP -> autenticação/autorização -> serviços -> PostgreSQL real."""
    database_url = postgres_inventory_database
    application = create_app(
        storage_backend="postgres",
        postgres_connection_factory=lambda: psycopg.connect(database_url),
    )
    principal = AuthenticatedPrincipal(
        subject="synthetic-google-subject",
        email="admin@example.invalid",
        profile="Admin",
        account_status="Ativo",
    )

    async def authenticated_principal():
        return principal

    application.dependency_overrides[get_current_principal] = authenticated_principal
    client = TestClient(application)

    created = client.post(
        "/api/v1/estoque",
        json={
            "item": "Produto HTTP sintético",
            "quantidade": 12,
            "minimo": 1,
            "maximo": 30,
            "unidade": "un",
        },
    )
    assert created.status_code == 201, created.text
    product = created.json()
    product_id = product["id"]
    assert product["quantidade"] == 12

    listed = client.get("/api/v1/estoque")
    assert listed.status_code == 200, listed.text
    assert any(item["id"] == product_id for item in listed.json())

    movement = client.post(
        "/api/v1/acertos-estoque",
        json={
            "tipo": "Saída",
            "produtoId": product_id,
            "quantidade": 3,
            "motivo": "Consumo de teste sintético",
        },
    )
    assert movement.status_code == 201, movement.text
    movement_id = movement.json()["id"]

    refreshed = client.get("/api/v1/estoque")
    assert refreshed.status_code == 200, refreshed.text
    persisted_product = next(item for item in refreshed.json() if item["id"] == product_id)
    assert persisted_product["quantidade"] == 9

    history = client.get("/api/v1/acertos-estoque")
    assert history.status_code == 200, history.text
    assert any(item["id"] == movement_id for item in history.json())

    with psycopg.connect(database_url) as connection:
        audit_rows = connection.execute(
            """
            SELECT action, entity_type, entity_id, outcome
            FROM bravo_shadow.audit_events
            WHERE entity_id IN (%s, %s)
            ORDER BY action
            """,
            (product_id, movement_id),
        ).fetchall()

    assert audit_rows == [
        ("acertos_estoque:create", "acerto_estoque", movement_id, "success"),
        ("estoque:create", "estoque", product_id, "success"),
    ]


def test_hosted_stock_permissions_create_update_and_rollback(postgres_inventory_database):
    """Exercise the proposed grants only against the guarded disposable database."""
    url = postgres_inventory_database
    proposal = (Path(__file__).resolve().parents[2] / "docs" /
                "sql-estoque-permissoes-hosted-revisao.sql").read_text(encoding="utf-8")
    assert proposal.rstrip().endswith("rollback;")
    with psycopg.connect(url, autocommit=True) as connection:
        connection.execute("""
            DO $$ BEGIN
                IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'bravo_shadow_auth_preview') THEN
                    CREATE ROLE bravo_shadow_auth_preview NOLOGIN NOBYPASSRLS;
                END IF;
            END $$;
            GRANT USAGE ON SCHEMA bravo_shadow TO bravo_shadow_auth_preview;
            GRANT SELECT (id, item, quantidade, minimo, maximo, etiqueta, foto_nome,
                foto_compactada_gzip, marca, linha, fabricante, data_cadastro, setor,
                unidade, valor_unitario, status, cor, foto_path, created_at, excluido_em)
                ON bravo_shadow.estoque TO bravo_shadow_auth_preview;
            GRANT SELECT (produto_id) ON bravo_shadow.acertos_estoque TO bravo_shadow_auth_preview;
            GRANT INSERT ON bravo_shadow.audit_events TO bravo_shadow_auth_preview;
            CREATE POLICY hosted_stock_baseline_read ON bravo_shadow.estoque
                FOR SELECT TO bravo_shadow_auth_preview USING (true);
            CREATE POLICY hosted_movement_baseline_read ON bravo_shadow.acertos_estoque
                FOR SELECT TO bravo_shadow_auth_preview USING (true);
        """, prepare=False)
        # Commit the proposed grants solely in this isolated fixture.
        connection.execute(proposal.rstrip().removesuffix("rollback;") + "commit;", prepare=False)

    def restricted_connection():
        connection = psycopg.connect(url, autocommit=True)
        connection.execute("SET ROLE bravo_shadow_auth_preview")
        connection.autocommit = False
        return connection

    repository = PostgresEstoqueRepository(restricted_connection)
    sink = PostgresAuditSink(restricted_connection)
    item_id = f"est_shadow_{uuid4().hex}"
    item = EstoqueItem(id=item_id, item="Produto sintético", etiqueta="TEST-123",
                       fornecedor="Fornecedor teste", origem="Compra", senhaCadeado="0123")
    def event(action, request_id="test-request"):
        return AuditEvent(actor_subject="test-subject", action=action, entity_type="estoque",
                          entity_id=item_id, outcome="success", request_id=request_id)

    repository.add_audited(item_id, item, event("estoque:create"), sink)
    assert repository.get(item_id) == item
    updated = item.model_copy(update={"origem": "Doação"})
    repository.replace_audited(item_id, updated, event("estoque:update"), sink)
    assert repository.get(item_id) == updated

    with pytest.raises(psycopg.Error):
        repository.replace_audited(item_id, item, event("estoque:unauthorized"), sink)
    assert repository.get(item_id) == updated
    with pytest.raises(psycopg.Error):
        repository.delete_audited(item_id, event("estoque:delete"), sink)

    with psycopg.connect(url) as connection:
        assert connection.execute(
            "SELECT count(*) FROM bravo_shadow.audit_events WHERE entity_id = %s",
            (item_id,),
        ).fetchone()[0] == 2
        for role in ("anon", "authenticated"):
            assert not connection.execute(
                "SELECT has_column_privilege(%s, 'bravo_shadow.estoque', 'senha_cadeado', 'SELECT')",
                (role,),
            ).fetchone()[0]


@pytest.mark.parametrize("domain", ["moradores", "financeiro"])
def test_hosted_cadastro_permissions_and_audit_rollback(postgres_inventory_database, domain):
    from app.core.postgres_cadastros import PostgresMoradoresRepository
    from app.core.postgres_repositories import PostgresFinanceiroRepository
    from app.modules.moradores.schemas import Morador
    from app.modules.financeiro.schemas import FinanceiroTitulo

    url = postgres_inventory_database
    docs = Path(__file__).resolve().parents[2] / "docs"
    with psycopg.connect(url, autocommit=True) as connection:
        connection.execute("""
            DO $$ BEGIN
                IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'bravo_shadow_auth_preview') THEN
                    CREATE ROLE bravo_shadow_auth_preview NOLOGIN NOBYPASSRLS;
                END IF;
            END $$;
            GRANT USAGE ON SCHEMA bravo_shadow TO bravo_shadow_auth_preview;
            GRANT INSERT ON bravo_shadow.audit_events TO bravo_shadow_auth_preview;
            GRANT SELECT (id, bloco, apartamento, nome, email, telefone, cpf, pet_nome, vaga_garagem, excluido_em, inativado_em)
                ON bravo_shadow.moradores TO bravo_shadow_auth_preview;
            GRANT SELECT (id, tipo, plano_conta_id, historico, valor, created_at, version)
                ON bravo_shadow.financeiro TO bravo_shadow_auth_preview;
            CREATE POLICY hosted_resident_baseline_read ON bravo_shadow.moradores
                FOR SELECT TO bravo_shadow_auth_preview USING (true);
            CREATE POLICY hosted_finance_baseline_read ON bravo_shadow.financeiro
                FOR SELECT TO bravo_shadow_auth_preview USING (true);
        """, prepare=False)
        if domain == "moradores":
            # O Supabase hospedado já possui estes campos legados; reproduzir
            # a estrutura exclusivamente na fixture descartável protegida.
            connection.execute("""
                ALTER TABLE bravo_shadow.moradores
                    ADD COLUMN IF NOT EXISTS condicao text NOT NULL DEFAULT '',
                    ADD COLUMN IF NOT EXISTS proprietario_nome text NOT NULL DEFAULT '',
                    ADD COLUMN IF NOT EXISTS proprietario_tel text NOT NULL DEFAULT '';
            """, prepare=False)
        if domain == "financeiro":
            sql = (docs / "sql-financeiro-metadados-revisao.sql").read_text(encoding="utf-8")
            assert sql.rstrip().endswith("ROLLBACK;")
            connection.execute(sql.rstrip().removesuffix("ROLLBACK;") + "COMMIT;", prepare=False)
        sql = (docs / f"sql-{domain}-permissoes-hosted-revisao.sql").read_text(encoding="utf-8")
        assert sql.rstrip().endswith("ROLLBACK;")
        connection.execute(sql.rstrip().removesuffix("ROLLBACK;") + "COMMIT;", prepare=False)

    def restricted_connection():
        connection = psycopg.connect(url, autocommit=True)
        connection.execute("SET ROLE bravo_shadow_auth_preview")
        connection.autocommit = False
        return connection

    sink = PostgresAuditSink(restricted_connection)
    resident = domain == "moradores"
    item_id = ("mor_shadow_" if resident else "fin_shadow_") + uuid4().hex
    entity = "morador" if resident else "financeiro"
    def event(action):
        return AuditEvent(actor_subject="synthetic-subject", action=f"{domain}:{action}",
                          entity_type=entity, entity_id=item_id, outcome="success",
                          request_id="synthetic-request")

    if resident:
        repository = PostgresMoradoresRepository(restricted_connection)
        item = Morador(id=item_id, bloco="A", apartamento="101", nome="Sintético",
                       condicao="Inquilino", proprietarioNome="Proprietário sintético")
        updated = item.model_copy(update={"condicao": "Proprietário"})
        repository.add_audited(item, event("create"), sink)
        assert repository.get(item_id) == item
        repository.replace_audited(item_id, updated, event("update"), sink)
        with pytest.raises(psycopg.Error):
            repository.replace_audited(item_id, item, event("unauthorized"), sink)
        assert repository.get(item_id) == updated
    else:
        repository = PostgresFinanceiroRepository(restricted_connection)
        item = FinanceiroTitulo(id=item_id, tipo="Receber", historico="Sintético",
                                valor=Decimal("10.25"), situacao="Pendente")
        repository.add_audited(item, event("create"), sink)
        stored = repository.get(item_id)
        assert stored.valor == Decimal("10.25")
        updated = stored.model_copy(update={"situacao": "Cancelado"})
        version = repository.replace_if_version_audited(updated, stored.version, event("update"), sink)
        with pytest.raises(psycopg.Error):
            repository.replace_if_version_audited(stored, version, event("unauthorized"), sink)
        assert repository.get(item_id).situacao == "Cancelado"
        assert repository.get(item_id).version == version

    with pytest.raises(psycopg.Error):
        repository.delete_audited(item_id, event("delete"), sink)
    with psycopg.connect(url) as connection:
        assert connection.execute(
            "SELECT count(*) FROM bravo_shadow.audit_events WHERE entity_id = %s", (item_id,)
        ).fetchone()[0] == 2
        for role in ("anon", "authenticated"):
            assert not connection.execute(
                "SELECT has_any_column_privilege(%s, %s, 'SELECT')",
                (role, f"bravo_shadow.{domain}"),
            ).fetchone()[0]
        assert not connection.execute(
            "SELECT has_table_privilege('bravo_shadow_auth_preview', %s, 'DELETE')",
            (f"bravo_shadow.{domain}",),
        ).fetchone()[0]


def test_document_metadata_update_preserves_content_and_rolls_back_on_audit_failure(postgres_inventory_database):
    from app.core.postgres_catalogs import PostgresDocumentosRepository
    from app.modules.documentos.schemas import Documento

    url = postgres_inventory_database
    factory = lambda: psycopg.connect(url)
    repository = PostgresDocumentosRepository(factory)
    sink = PostgresAuditSink(factory)
    item_id = f"doc_shadow_{uuid4().hex}"
    item = Documento(id=item_id, pasta="Geral", titulo="Original", nomeArquivo="ata.pdf",
                     arquivoCompactadoGzip="H4sIAAAAAAAC/1MNcHHTNdQz4TJUMFDIT8risrFR0A+pLEhV0HdOLEnMyU9XsLPjSs1LAcmpqrr6u3EBAARwAM8zAAAA")

    def event(action):
        return AuditEvent(actor_subject="synthetic-subject", action=action,
                          entity_type="documento", entity_id=item_id, outcome="success",
                          request_id="synthetic-request")

    repository.add_audited(item_id, item, event("documentos:create"), sink)
    repository.update_metadata_audited(item_id, "Atas", None, "Revisado",
                                       event("documentos:update"), sink)
    expected = item.model_copy(update={"pasta": "Atas", "titulo": "Revisado"})
    assert repository.get(item_id) == expected

    class FailingSink:
        def append_in_transaction(self, connection, event):
            sink.append_in_transaction(connection, event)
            raise RuntimeError("forced document audit failure")

    with pytest.raises(RuntimeError, match="forced document audit failure"):
        repository.update_metadata_audited(item_id, "Outra", None, "Não confirmado",
                                           event("documentos:update"), FailingSink())
    assert repository.get(item_id) == expected
    with psycopg.connect(url) as connection:
        assert connection.execute(
            "SELECT count(*) FROM bravo_shadow.audit_events WHERE entity_id = %s", (item_id,)
        ).fetchone()[0] == 2


def test_hosted_document_permissions_private_access_and_atomic_writes(postgres_inventory_database):
    from app.core.postgres_catalogs import PostgresDocumentosRepository
    from app.modules.documentos.schemas import Documento

    url = postgres_inventory_database
    proposal = (Path(__file__).resolve().parents[2] / "docs" /
                "sql-documentos-permissoes-hosted-revisao.sql").read_text(encoding="utf-8")
    assert proposal.rstrip().endswith("ROLLBACK;")
    with psycopg.connect(url, autocommit=True) as connection:
        connection.execute("""
            DO $$ BEGIN
                IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'bravo_shadow_auth_preview') THEN
                    CREATE ROLE bravo_shadow_auth_preview NOLOGIN NOBYPASSRLS;
                END IF;
            END $$;
            GRANT USAGE ON SCHEMA bravo_shadow TO bravo_shadow_auth_preview;
            GRANT SELECT (id, pasta, categoria_id, titulo, nome_arquivo,
                          arquivo_compactado_gzip, created_at, updated_at, version, excluido_em, inativado_em)
                ON bravo_shadow.documentos TO bravo_shadow_auth_preview;
            GRANT INSERT ON bravo_shadow.audit_events TO bravo_shadow_auth_preview;
            CREATE POLICY hosted_document_baseline_read ON bravo_shadow.documentos
                FOR SELECT TO bravo_shadow_auth_preview USING (true);
        """, prepare=False)
        connection.execute(proposal.rstrip().removesuffix("ROLLBACK;") + "COMMIT;", prepare=False)

    def restricted_connection():
        connection = psycopg.connect(url, autocommit=True)
        connection.execute("SET ROLE bravo_shadow_auth_preview")
        connection.autocommit = False
        return connection

    repository = PostgresDocumentosRepository(restricted_connection)
    sink = PostgresAuditSink(restricted_connection)
    item_id = f"doc_shadow_{uuid4().hex}"
    item = Documento(id=item_id, pasta="Geral", titulo="Original", nomeArquivo="ata.pdf",
                     arquivoCompactadoGzip="H4sIAAAAAAAC/1MNcHHTNdQz4TJUMFDIT8risrFR0A+pLEhV0HdOLEnMyU9XsLPjSs1LAcmpqrr6u3EBAARwAM8zAAAA")

    def event(action):
        return AuditEvent(actor_subject="synthetic-subject", action=action,
                          entity_type="documento", entity_id=item_id, outcome="success",
                          request_id="synthetic-request")

    repository.add_audited(item_id, item, event("documentos:create"), sink)
    assert repository.get(item_id) == item
    assert not hasattr(repository.list_metadata()[0], "arquivoCompactadoGzip")
    repository.update_metadata_audited(item_id, "Atas", None, "Revisado",
                                       event("documentos:update"), sink)
    expected = item.model_copy(update={"pasta": "Atas", "titulo": "Revisado"})
    assert repository.get(item_id) == expected
    with pytest.raises(psycopg.Error):
        repository.update_metadata_audited(item_id, "Outra", None, "Não autorizado",
                                           event("documentos:unauthorized"), sink)
    assert repository.get(item_id) == expected
    import base64
    import gzip
    replacement = expected.model_copy(update={"nomeArquivo": "novo.txt",
        "arquivoCompactadoGzip": base64.b64encode(gzip.compress(b"synthetic replacement")).decode("ascii")})
    repository.replace_audited(item_id, replacement, event("documentos:update"), sink)
    assert repository.get(item_id) == replacement
    with pytest.raises(psycopg.Error):
        repository.delete_audited(item_id, event("documentos:delete"), sink)
    assert repository.get(item_id) == replacement
    with psycopg.connect(url) as connection:
        assert connection.execute(
            "SELECT count(*) FROM bravo_shadow.audit_events WHERE entity_id = %s", (item_id,)
        ).fetchone()[0] == 3
        for role in ("anon", "authenticated", "service_role"):
            assert not connection.execute(
                "SELECT has_any_column_privilege(%s, 'bravo_shadow.documentos', 'SELECT')",
                (role,),
            ).fetchone()[0]
        for privilege in ("DELETE", "TRUNCATE"):
            assert not connection.execute(
                "SELECT has_table_privilege('bravo_shadow_auth_preview', 'bravo_shadow.documentos', %s)",
                (privilege,),
            ).fetchone()[0]


def test_vistorias_modelos_preserve_stock(postgres_inventory_database):
    url = postgres_inventory_database
    sql = Path(__file__).resolve().parents[1] / "app/modules/estoque/vistorias.sql"
    with psycopg.connect(url, autocommit=True) as conn:
        conn.execute(sql.read_text(encoding="utf-8"), prepare=False)
    app = create_app(storage_backend="postgres", postgres_connection_factory=lambda: psycopg.connect(url))
    principal = AuthenticatedPrincipal("synthetic-vistoria", "test@example.invalid", "Admin", "Ativo")
    async def identity():
        return principal
    client = TestClient(app)
    assert client.get("/api/v1/estoque/vistorias").status_code == 401
    assert client.get("/api/v1/estoque/modelos-vistoria").status_code == 401
    app.dependency_overrides[get_current_principal] = identity
    product = client.post("/api/v1/estoque", json={"item": "Cadeira teste", "setor": "Salão", "quantidade": 12})
    assert product.status_code == 201, product.text
    product_id = product.json()["id"]
    base = "/api/v1/estoque"
    model_id = str(uuid4())
    model = {"nome": "Entrega salão", "setor": "Salão", "tipo": "Entrega antes do uso", "produtos": [product_id], "ativo": True}
    wrong = client.post(base + "/modelos-vistoria", json={**model, "id": str(uuid4()), "setor": "Outro"})
    assert wrong.status_code == 422, wrong.text
    created = client.post(base + "/modelos-vistoria", json={**model, "id": model_id})
    assert created.status_code == 201, created.text
    listed = client.get(base + "/modelos-vistoria")
    assert listed.status_code == 200, listed.text
    assert listed.json()[0]["produtos"] == [product_id]
    visit_id = str(uuid4())
    visit = {"id": visit_id, "setor": "Salão", "data_vistoria": "2026-12-03", "tipo": model["tipo"],
             "itens": [{"produto_id": product_id, "quantidade_conferida": "10", "situacao": "Faltando"}]}
    duplicate = client.post(base + "/vistorias", json={**visit, "itens": visit["itens"] * 2})
    assert duplicate.status_code == 422, duplicate.text
    saved = client.post(base + "/vistorias", json=visit)
    assert saved.status_code == 201, saved.text
    assert client.post(base + "/vistorias", json=visit).status_code == 409
    edited = client.put(base + "/modelos-vistoria/" + model_id, json={**model, "nome": "Entrega revisada"})
    assert edited.status_code == 200, edited.text
    disabled = client.post(base + "/modelos-vistoria/" + model_id + "/inativar")
    assert disabled.status_code == 200, disabled.text
    assert client.get(base + "/modelos-vistoria").json() == []
    assert client.get(base + "/modelos-vistoria?incluir_inativos=true").json()[0]["ativo"] is False
    history = client.get(base + "/vistorias")
    assert history.status_code == 200, history.text
    row = history.json()[0]
    assert row["id"] == visit_id
    assert row["criado_por"] == principal.subject
    assert Decimal(row["itens"][0]["quantidade_esperada"]) == 12
    assert Decimal(row["itens"][0]["quantidade_conferida"]) == 10
    assert row["itens"][0]["situacao"] == "Faltando"
    assert "senhaCadeado" not in row["itens"][0]
    with psycopg.connect(url) as conn:
        assert conn.execute("SELECT quantidade FROM bravo_shadow.estoque WHERE id=%s", (product_id,)).fetchone()[0] == 12
        assert conn.execute("SELECT count(*) FROM bravo_shadow.vistorias_estoque").fetchone()[0] == 1
        for table in ("vistorias_estoque", "modelos_vistoria_estoque"):
            for role in ("anon", "authenticated", "service_role"):
                assert not conn.execute("SELECT has_table_privilege(%s, %s, 'SELECT')", (role, "bravo_shadow." + table)).fetchone()[0]
        actions = {r[0] for r in conn.execute("SELECT action FROM bravo_shadow.audit_events WHERE entity_id IN (%s,%s)", (visit_id, model_id)).fetchall()}
        assert {"estoque:vistoria_create", "estoque:modelo_create", "estoque:modelo_update", "estoque:modelo_deactivate"} <= actions


def test_stock_summary_and_private_photo_preserve_image(postgres_inventory_database):
    import base64
    import gzip
    url = postgres_inventory_database
    app = create_app(storage_backend="postgres", postgres_connection_factory=lambda: psycopg.connect(url))
    client = TestClient(app)
    base = "/api/v1/estoque"
    assert client.get(base + "/resumo-produtos").status_code == 401
    assert client.get(base + "/foto/unknown").status_code == 401
    principal = AuthenticatedPrincipal("synthetic-photo", "photo@example.invalid", "Admin", "Ativo")
    async def identity():
        return principal
    app.dependency_overrides[get_current_principal] = identity
    encoded = base64.b64encode(gzip.compress(b"synthetic photo fixture")).decode("ascii")
    payload = {"item": "Produto com foto", "quantidade": 7, "fotoNome": "produto.jpg",
               "fotoCompactadaGzip": encoded, "fotoPath": ""}
    created = client.post(base, json=payload)
    assert created.status_code == 201, created.text
    product_id = created.json()["id"]
    summary = client.get(base + "/resumo-produtos")
    assert summary.status_code == 200, summary.text
    row = next(x for x in summary.json() if x["id"] == product_id)
    assert row["temFotoCompactada"] is True
    assert "fotoCompactadaGzip" not in row
    assert row["quantidade"] == 7
    assert encoded not in summary.text
    photo = client.get(base + "/foto/" + product_id)
    assert photo.status_code == 200, photo.text
    assert photo.json() == {"id": product_id, "fotoNome": "produto.jpg",
                            "fotoCompactadaGzip": encoded, "fotoPath": ""}
    assert client.get(base + "/foto/missing").status_code == 404
    # Mirror the client contract: read the existing image before changing metadata.
    update = {**payload, **{k: v for k, v in photo.json().items() if k != "id"},
              "item": "Produto revisado"}
    edited = client.put(base + "/" + product_id, json=update)
    assert edited.status_code == 200, edited.text
    assert client.get(base + "/foto/" + product_id).json() == photo.json()
    assert next(x for x in client.get(base).json() if x["id"] == product_id)["fotoCompactadaGzip"] == encoded
    no_photo = client.post(base, json={"item": "Sem foto"})
    assert no_photo.status_code == 201
    rows = client.get(base + "/resumo-produtos").json()
    assert next(x for x in rows if x["id"] == no_photo.json()["id"])["temFotoCompactada"] is False
    app.dependency_overrides.clear()
    assert client.get(base + "/foto/" + product_id).status_code == 401


def test_catalog_status_migration_preserves_existing_records(postgres_inventory_database):
    from app.core.postgres_catalogs import PostgresCategoriasRepository, PostgresMotivosAcertoRepository
    url = postgres_inventory_database
    script = Path(__file__).resolve().parents[1] / "app/modules/categorias/inativacao_catalogos.sql"
    with psycopg.connect(url, autocommit=True) as conn:
        conn.execute("""
            DO $$ BEGIN
                IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'bravo_shadow_auth_preview') THEN
                    CREATE ROLE bravo_shadow_auth_preview NOLOGIN NOBYPASSRLS;
                END IF;
            END $$;
            GRANT USAGE ON SCHEMA bravo_shadow TO bravo_shadow_auth_preview;
            GRANT INSERT ON bravo_shadow.audit_events TO bravo_shadow_auth_preview;
            CREATE POLICY catalog_baseline_read ON bravo_shadow.categorias
                FOR SELECT TO bravo_shadow_auth_preview USING (true);
            CREATE POLICY catalog_baseline_read ON bravo_shadow.motivos_acerto
                FOR SELECT TO bravo_shadow_auth_preview USING (true);
            INSERT INTO bravo_shadow.categorias (id,nome) VALUES ('cat-old','Pasta original');
            INSERT INTO bravo_shadow.motivos_acerto (id,nome) VALUES ('mot-old','Motivo original');
            INSERT INTO bravo_shadow.categorias (id,nome) VALUES ('cat-unused','Pasta sem vínculo');
            INSERT INTO bravo_shadow.motivos_acerto (id,nome) VALUES ('mot-unused','Motivo sem vínculo');
            INSERT INTO bravo_shadow.estoque (id,item,quantidade,minimo,maximo)
                VALUES ('stock-old','Produto histórico',5,0,100);
            INSERT INTO bravo_shadow.acertos_estoque (id,data,tipo,produto_id,quantidade,motivo,motivo_id)
                VALUES ('movement-old',now(),'Entrada','stock-old',1,'Motivo original','mot-old');
            INSERT INTO bravo_shadow.documentos (id,titulo,nome_arquivo,arquivo_compactado_gzip,categoria_id)
                VALUES ('doc-old','Documento histórico','ata.txt','fixture','cat-old');
        """, prepare=False)
        conn.execute(script.read_text(encoding="utf-8"), prepare=False)
        conn.execute(script.read_text(encoding="utf-8"), prepare=False)

    def restricted_connection():
        conn = psycopg.connect(url, autocommit=True)
        conn.execute("SET ROLE bravo_shadow_auth_preview")
        conn.autocommit = False
        return conn

    # Audit constraints may be stricter than the new catalog actions: exercise
    # the real sink rather than replacing it with an in-memory stub.
    sink = PostgresAuditSink(restricted_connection)
    for repository_type, key, entity, item_id in [
        (PostgresCategoriasRepository, "categorias", "categoria", "cat-old"),
        (PostgresMotivosAcertoRepository, "motivos_estoque", "motivo_estoque", "mot-old"),
    ]:
        repository = repository_type(restricted_connection)
        original = repository.get(item_id)
        assert original.inativo is False
        def event(action):
            return AuditEvent(actor_subject="synthetic-catalog", action=f"{key}:{action}",
                              entity_type=entity, entity_id=item_id, outcome="success",
                              request_id=f"test-{action}")
        repository.replace_audited(item_id, original.model_copy(update={"nome": "Nome revisado"}), event("update"), sink)
        repository.set_inactive_audited(item_id, True, event("deactivate"), sink)
        assert repository.get(item_id).inativo is True
        repository.set_inactive_audited(item_id, False, event("reactivate"), sink)
        assert repository.get(item_id).nome == "Nome revisado"
        assert repository.get(item_id).inativo is False
        # Active records cannot be deleted even by the restricted backend.
        with pytest.raises(HTTPException) as active_error:
            repository.delete_audited(item_id, event("delete"), sink)
        assert active_error.value.status_code == 404
        repository.set_inactive_audited(item_id, True, event("deactivate"), sink)
        # Historical references remain protected by foreign keys.
        with pytest.raises(HTTPException) as linked_error:
            repository.delete_audited(item_id, event("delete"), sink)
        assert linked_error.value.status_code == 409
        assert repository.get(item_id).inativo is True
        repository.set_inactive_audited(item_id, False, event("reactivate"), sink)
        unused_id = "cat-unused" if key == "categorias" else "mot-unused"
        def unused_event(action):
            return AuditEvent(actor_subject="synthetic-catalog", action=f"{key}:{action}",
                              entity_type=entity, entity_id=unused_id, outcome="success",
                              request_id=f"test-unused-{action}")
        repository.set_inactive_audited(unused_id, True, unused_event("deactivate"), sink)
        repository.delete_audited(unused_id, unused_event("delete"), sink)
        assert repository.get(unused_id) is None

    with psycopg.connect(url) as conn:
        assert conn.execute("SELECT categoria_id FROM bravo_shadow.documentos WHERE id='doc-old'").fetchone()[0] == "cat-old"
        for table in ("categorias", "motivos_acerto"):
            for role in ("anon", "authenticated", "service_role"):
                assert not conn.execute("SELECT has_any_column_privilege(%s, %s, 'UPDATE')", (role, "bravo_shadow." + table)).fetchone()[0]
                assert not conn.execute("SELECT has_table_privilege(%s, %s, 'DELETE')", (role, "bravo_shadow." + table)).fetchone()[0]
            assert conn.execute("SELECT has_table_privilege('bravo_shadow_auth_preview', %s, 'DELETE')", ("bravo_shadow." + table,)).fetchone()[0]
        assert conn.execute("SELECT motivo_id FROM bravo_shadow.acertos_estoque WHERE id='movement-old'").fetchone()[0] == "mot-old"
        assert conn.execute("SELECT count(*) FROM bravo_shadow.audit_events WHERE entity_id IN ('cat-old','mot-old')").fetchone()[0] == 10
        assert conn.execute("SELECT count(*) FROM bravo_shadow.audit_events WHERE entity_id IN ('cat-unused','mot-unused') AND action LIKE '%:delete'").fetchone()[0] == 2
