from fastapi import HTTPException
import pytest

from app.core.postgres_catalogs import (
    PostgresCategoriasRepository,
    PostgresDocumentosRepository,
    PostgresMotivosAcertoRepository,
)
from app.modules.categorias.schemas import Categoria
from app.modules.documentos.schemas import Documento
from app.modules.motivos_acerto.schemas import MotivoAcerto


class ForeignKeyError(Exception):
    sqlstate = "23503"


class Cursor:
    def __init__(self, connection):
        self.connection = connection
        self.rowcount = 1

    def execute(self, sql, params=()):
        self.connection.calls.append((sql, params))
        if self.connection.error is not None:
            raise self.connection.error
        if sql.lstrip().startswith("SELECT"):
            self.connection.row = self.connection.row_value
        self.rowcount = self.connection.rowcount

    def fetchone(self):
        return self.connection.row

    def fetchall(self):
        return self.connection.rows

    def close(self):
        self.connection.cursor_closed += 1


class Connection:
    def __init__(self, *, row=None, rows=None, error=None, rowcount=1):
        self.row_value = row
        self.row = None
        self.rows = rows or []
        self.error = error
        self.rowcount = rowcount
        self.calls = []
        self.commits = 0
        self.rollbacks = 0
        self.closed = 0
        self.cursor_closed = 0

    def cursor(self):
        return Cursor(self)

    def commit(self):
        self.commits += 1

    def rollback(self):
        self.rollbacks += 1

    def close(self):
        self.closed += 1


def factory(connection):
    return lambda: connection


def test_categories_repository_maps_and_inserts_catalog_entries():
    connection = Connection(row=("cat_1", "Manutenção", False))
    repository = PostgresCategoriasRepository(factory(connection))

    assert repository.get("cat_1") == Categoria(id="cat_1", nome="Manutenção")
    repository.add("cat_2", Categoria(id="cat_2", nome="Financeiro"))

    assert "bravo_shadow.categorias" in connection.calls[0][0]
    assert connection.calls[1][1] == ("cat_2", "Financeiro")
    assert connection.commits == 2
    assert connection.closed == 2


def test_reason_delete_translates_foreign_key_to_conflict():
    connection = Connection(error=ForeignKeyError("referenced"))
    repository = PostgresMotivosAcertoRepository(factory(connection))

    with pytest.raises(HTTPException) as error:
        repository.delete("mot_1")

    assert error.value.status_code == 409
    assert "motivos_acerto" in connection.calls[0][0]
    assert connection.rollbacks == 1
    assert connection.commits == 0


def test_document_repository_preserves_category_and_compressed_file():
    connection = Connection()
    repository = PostgresDocumentosRepository(factory(connection))
    document = Documento(
        id="doc_1", pasta="Financeiro", categoriaId="cat_1",
        titulo="Nota fiscal", nomeArquivo="nota.pdf",
        arquivoCompactadoGzip="H4sIAAAAA",
    )

    repository.add(document.id, document)

    sql, params = connection.calls[0]
    assert "bravo_shadow.documentos" in sql
    assert params == (
        "doc_1", "Financeiro", "cat_1", "Nota fiscal", "nota.pdf", "H4sIAAAAA",
    )
    assert connection.commits == 1
    assert connection.closed == 1


def test_document_repository_maps_nullable_category():
    connection = Connection(row=(
        "doc_2", "Geral", None, "Contrato", "contrato.pdf", "gzip-data",
    ))
    repository = PostgresDocumentosRepository(factory(connection))

    document = repository.get("doc_2")

    assert document.categoriaId is None
    assert document.pasta == "Geral"
    assert document.arquivoCompactadoGzip == "gzip-data"


def test_category_delete_translates_document_reference_to_conflict():
    connection = Connection(error=ForeignKeyError("referenced"))
    repository = PostgresCategoriasRepository(factory(connection))

    with pytest.raises(HTTPException) as error:
        repository.delete("cat_1")

    assert error.value.status_code == 409
    assert connection.rollbacks == 1



def test_postgres_storage_wires_all_persistent_catalog_repositories_without_connecting():
    from app.core.storage import build_storage_services
    from app.core.postgres_catalogs import (
        PostgresCategoriasRepository,
        PostgresDocumentosRepository,
        PostgresMotivosAcertoRepository,
    )

    def unexpected_connection():
        raise AssertionError("A connection factory não deve ser chamada na montagem dos serviços.")

    services = build_storage_services("postgres", connection_factory=unexpected_connection)

    assert isinstance(services.categorias.repository._repository, PostgresCategoriasRepository)
    assert isinstance(services.documentos.repository._repository, PostgresDocumentosRepository)
    assert isinstance(services.motivos_acerto.repository._repository, PostgresMotivosAcertoRepository)


class AuditSink:
    def __init__(self, *, fail=False):
        self.events = []
        self.fail = fail
        self.connection = None

    def append_in_transaction(self, connection, event):
        self.connection = connection
        if self.fail:
            raise RuntimeError("audit insert failed")
        self.events.append(event)


@pytest.mark.parametrize(
    ("repository_type", "item", "item_id", "table"),
    [
        (PostgresCategoriasRepository, Categoria(id="cat_1", nome="Financeiro"), "cat_1", "categorias"),
        (PostgresMotivosAcertoRepository, MotivoAcerto(id="mot_1", nome="Quebra"), "mot_1", "motivos_acerto"),
    ],
)
def test_catalog_create_audit_uses_same_transaction(repository_type, item, item_id, table):
    connection = Connection()
    sink = AuditSink()
    repository = repository_type(factory(connection))
    event = object()

    repository.add_audited(item_id, item, event, sink)

    assert "pg_advisory_xact_lock" in connection.calls[0][0]
    assert connection.calls[0][1] == ("bravo_shadow." + table,)
    assert "lower(btrim(nome))" in connection.calls[1][0]
    assert connection.calls[1][1] == (item.nome,)
    assert "INSERT INTO bravo_shadow." + table in connection.calls[2][0]
    assert connection.calls[2][1] == (item_id, item.nome)
    assert sink.connection is connection
    assert sink.events == [event]
    assert connection.commits == 1
    assert connection.rollbacks == 0


@pytest.mark.parametrize(
    ("repository_type", "item_id", "table"),
    [
        (PostgresCategoriasRepository, "cat_1", "categorias"),
        (PostgresMotivosAcertoRepository, "mot_1", "motivos_acerto"),
    ],
)
def test_catalog_audit_failure_rolls_back_delete(repository_type, item_id, table):
    connection = Connection()
    sink = AuditSink(fail=True)
    repository = repository_type(factory(connection))

    with pytest.raises(RuntimeError, match="audit insert failed"):
        repository.delete_audited(item_id, object(), sink)

    assert table in connection.calls[0][0]
    assert sink.connection is connection
    assert connection.commits == 0
    assert connection.rollbacks == 1


@pytest.mark.parametrize(
    ("repository_type", "item_id"),
    [(PostgresCategoriasRepository, "cat_missing"), (PostgresMotivosAcertoRepository, "mot_missing")],
)
def test_catalog_audited_delete_missing_row_does_not_write_audit(repository_type, item_id):
    connection = Connection(rowcount=0)
    sink = AuditSink()
    repository = repository_type(factory(connection))

    with pytest.raises(HTTPException) as error:
        repository.delete_audited(item_id, object(), sink)

    assert error.value.status_code == 404
    assert sink.events == []
    assert connection.commits == 0
    assert connection.rollbacks == 1


@pytest.mark.parametrize("operation", ["add", "replace", "delete"])
def test_document_mutation_and_audit_share_transaction(operation):
    connection = Connection()
    sink = AuditSink()
    repository = PostgresDocumentosRepository(factory(connection))
    document = Documento(
        id="doc_1", pasta="Financeiro", categoriaId=None,
        titulo="Ata", nomeArquivo="ata.pdf", arquivoCompactadoGzip="gzip-data",
    )
    event = object()

    if operation == "add":
        repository.add_audited(document.id, document, event, sink)
    elif operation == "replace":
        repository.replace_audited(document.id, document, event, sink)
    else:
        repository.delete_audited(document.id, event, sink)

    assert len(connection.calls) == 1
    assert "bravo_shadow.documentos" in connection.calls[0][0]
    assert sink.connection is connection
    assert sink.events == [event]
    assert connection.commits == 1
    assert connection.rollbacks == 0


@pytest.mark.parametrize("operation", ["add", "replace", "delete"])
def test_document_audit_failure_rolls_back_mutation(operation):
    connection = Connection()
    sink = AuditSink(fail=True)
    repository = PostgresDocumentosRepository(factory(connection))
    document = Documento(
        id="doc_1", pasta="Financeiro", categoriaId=None,
        titulo="Ata", nomeArquivo="ata.pdf", arquivoCompactadoGzip="gzip-data",
    )

    with pytest.raises(RuntimeError, match="audit insert failed"):
        if operation == "add":
            repository.add_audited(document.id, document, object(), sink)
        elif operation == "replace":
            repository.replace_audited(document.id, document, object(), sink)
        else:
            repository.delete_audited(document.id, object(), sink)

    assert connection.commits == 0
    assert connection.rollbacks == 1


@pytest.mark.parametrize(
    ("repository_type", "item"),
    [
        (PostgresCategoriasRepository, Categoria(id="cat_new", nome="Financeiro")),
        (PostgresMotivosAcertoRepository, MotivoAcerto(id="mot_new", nome="Quebra")),
    ],
)
def test_duplicate_catalog_create_rolls_back_without_insert_or_audit(repository_type, item):
    connection = Connection(row=("existing_id",))
    sink = AuditSink()
    repository = repository_type(factory(connection))
    with pytest.raises(HTTPException) as error:
        repository.add_audited(item.id, item, object(), sink)
    assert error.value.status_code == 409
    assert len(connection.calls) == 2
    assert "pg_advisory_xact_lock" in connection.calls[0][0]
    assert not any("INSERT INTO" in sql for sql, _ in connection.calls)
    assert sink.events == []
    assert connection.commits == 0
    assert connection.rollbacks == 1
    assert connection.closed == 1


@pytest.mark.parametrize(
    ("repository_type", "item"),
    [
        (PostgresCategoriasRepository, Categoria(id="cat_new", nome="Financeiro")),
        (PostgresMotivosAcertoRepository, MotivoAcerto(id="mot_new", nome="Quebra")),
    ],
)
def test_catalog_create_audit_failure_rolls_back_insert(repository_type, item):
    connection = Connection()
    sink = AuditSink(fail=True)
    repository = repository_type(factory(connection))
    with pytest.raises(RuntimeError, match="audit insert failed"):
        repository.add_audited(item.id, item, object(), sink)
    assert any("INSERT INTO" in sql for sql, _ in connection.calls)
    assert connection.commits == 0
    assert connection.rollbacks == 1
    assert connection.closed == 1


@pytest.mark.parametrize("repository_type", [PostgresCategoriasRepository, PostgresMotivosAcertoRepository])
@pytest.mark.parametrize("inactive", [True, False])
def test_catalog_status_change_and_audit_share_transaction(repository_type, inactive):
    connection = Connection()
    sink = AuditSink()
    event = object()
    repository = repository_type(factory(connection))
    repository.set_inactive_audited("catalog_1", inactive, event, sink)
    sql, params = connection.calls[0]
    assert "inativado_em" in sql
    assert params == (inactive, "catalog_1")
    assert sink.events == [event]
    assert sink.connection is connection
    assert connection.commits == 1


@pytest.mark.parametrize("repository_type", [PostgresCategoriasRepository, PostgresMotivosAcertoRepository])
def test_catalog_status_change_rolls_back_when_audit_fails(repository_type):
    connection = Connection()
    sink = AuditSink(fail=True)
    repository = repository_type(factory(connection))
    with pytest.raises(RuntimeError, match="audit insert failed"):
        repository.set_inactive_audited("catalog_1", True, object(), sink)
    assert connection.commits == 0
    assert connection.rollbacks == 1


@pytest.mark.parametrize("repository_type", [PostgresCategoriasRepository, PostgresMotivosAcertoRepository])
def test_catalog_inactive_state_is_read_from_database(repository_type):
    connection = Connection(row=("catalog_1", "Histórico", True))
    repository = repository_type(factory(connection))
    assert repository.get("catalog_1").inativo is True
