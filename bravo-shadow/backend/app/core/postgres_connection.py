from __future__ import annotations

import os
from collections.abc import Callable
from typing import Any


def create_postgres_connection_factory(
    database_url: str | None = None,
) -> Callable[[], Any]:
    """Cria uma fábrica DB-API Psycopg sem abrir conexão durante o startup.

    A URL é lida somente no backend. Nenhuma credencial é embutida no código
    ou enviada ao frontend. Por padrão cada chamada abre uma conexão nova; o pool é opcional.
    """
    conninfo = (database_url or os.getenv("BRAVO_DATABASE_URL", "")).strip()
    if not conninfo:
        raise ValueError(
            "BRAVO_DATABASE_URL é obrigatória quando BRAVO_STORAGE_BACKEND=postgres."
        )
    if not conninfo.startswith(("postgresql://", "postgres://")):
        raise ValueError(
            "BRAVO_DATABASE_URL deve usar uma URL PostgreSQL (postgresql://)."
        )

    try:
        from psycopg import connect
    except ImportError as exc:
        raise RuntimeError(
            "O driver Psycopg não está instalado. Instale backend/requirements.txt."
        ) from exc

    def connect_once():
        return connect(
            conninfo,
            connect_timeout=5,
            application_name="bravo-shadow-api",
        )

    if os.getenv("BRAVO_CONNECTION_POOL", "").strip() != "1":
        return connect_once

    # Optional and lazy: one small pool per server instance.
    # Existing callers retain their commit/rollback/close contract.
    from threading import Lock
    try:
        from psycopg_pool import ConnectionPool
    except ImportError:
        # A dependency packaging failure must not prevent the API from starting.
        # Keep the same PostgreSQL credentials, permissions and audit behavior.
        import logging
        logging.getLogger(__name__).warning(
            "Pool PostgreSQL indisponível; usando conexão direta."
        )
        return connect_once

    lock = Lock()
    pool = None

    class Lease:
        def __init__(self, owner, connection):
            self._owner = owner
            self._connection = connection

        def __getattr__(self, name):
            if self._connection is None:
                raise RuntimeError("Conexão já devolvida.")
            return getattr(self._connection, name)

        def close(self):
            connection = self._connection
            if connection is None:
                return
            self._connection = None
            self._owner.putconn(connection)

        def __enter__(self):
            return self

        def __exit__(self, exc_type, exc, traceback):
            try:
                if exc_type is None:
                    self.commit()
                else:
                    self.rollback()
            finally:
                self.close()
            return False

    def borrow():
        nonlocal pool
        with lock:
            if pool is None:
                pool = ConnectionPool(
                    conninfo,
                    kwargs={"connect_timeout": 5, "application_name": "bravo-shadow-api"},
                    min_size=0,
                    max_size=3,
                    timeout=6,
                    max_idle=60,
                    max_lifetime=600,
                    max_waiting=12,
                    check=ConnectionPool.check_connection,
                    open=False,
                )
                pool.open()
            owner = pool
        return Lease(owner, owner.getconn())

    return borrow


def create_migration_postgres_connection_factory(
    database_url: str | None = None,
) -> Callable[[], Any]:
    """Cria conexão exclusiva de preparação, sem fallback para a URL runtime.

    A credencial deve existir somente no ambiente controlado de preparação.
    Esta função não é importada nem chamada pelo startup da API.
    """
    conninfo = (
        database_url
        if database_url is not None
        else os.getenv("BRAVO_MIGRATION_DATABASE_URL", "")
    ).strip()
    if not conninfo:
        raise ValueError(
            "BRAVO_MIGRATION_DATABASE_URL é obrigatória para preparação controlada."
        )
    if not conninfo.startswith(("postgresql://", "postgres://")):
        raise ValueError(
            "BRAVO_MIGRATION_DATABASE_URL deve usar uma URL PostgreSQL (postgresql://)."
        )

    runtime_conninfo = os.getenv("BRAVO_DATABASE_URL", "").strip()
    if runtime_conninfo and conninfo == runtime_conninfo:
        raise ValueError(
            "A credencial de preparação deve ser diferente da credencial runtime."
        )

    try:
        from psycopg import connect
    except ImportError as exc:
        raise RuntimeError(
            "O driver Psycopg não está instalado. Instale backend/requirements.txt."
        ) from exc

    def connect_once():
        return connect(
            conninfo,
            connect_timeout=5,
            application_name="bravo-shadow-migration-preparation",
        )

    return connect_once

