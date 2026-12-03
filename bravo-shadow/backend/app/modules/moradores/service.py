from uuid import uuid4
import os

from app.core.authorization import AuthenticatedPrincipal
from app.core.audit import AuditEvent

from fastapi import HTTPException, status

from app.core.repositories import CollectionRepository, InMemoryCollectionRepository
from .schemas import Morador, MoradorInput, MoradorImportBatch
from .import_validation import preview_import


class MoradoresService:
    def __init__(
        self,
        repository: CollectionRepository[Morador, str] | None = None,
        audit_sink=None,
    ) -> None:
        self.repository = repository if repository is not None else InMemoryCollectionRepository()
        self._items = getattr(self.repository, "_items", {})
        self.audit_sink = audit_sink

    def _require_audited_write(self, actor: AuthenticatedPrincipal | None) -> None:
        if self.audit_sink is not None and (
            not isinstance(actor, AuthenticatedPrincipal)
            or actor.account_status != "Ativo"
            or not isinstance(actor.subject, str)
            or not actor.subject.strip()
        ):
            raise HTTPException(status_code=403, detail="Identidade interna ativa obrigatória para alterar este cadastro.")

    def _audit_event(self, actor: AuthenticatedPrincipal, action: str, item_id: str, request_id: str | None) -> AuditEvent:
        return AuditEvent(actor_subject=actor.subject.strip(), action=f"moradores:{action}", entity_type="morador", entity_id=item_id, outcome="success", request_id=request_id)

    def _audited_repository(self, method: str):
        operation = getattr(self.repository, method, None)
        if self.audit_sink is not None and (not callable(operation) or not callable(getattr(self.audit_sink, "append_in_transaction", None))):
            raise HTTPException(status_code=503, detail="Persistência e auditoria transacional indisponíveis. Nenhuma alteração foi confirmada.")
        return operation

    def list(self, bloco: str | None = None, busca: str | None = None, condicao: str | None = None) -> list[Morador]:
        items = self.repository.list()
        if bloco:
            items = [item for item in items if item.bloco.strip() == bloco.strip()]
        if busca:
            term = busca.casefold().strip()
            items = [
                item for item in items
                if term in item.nome.casefold() or term in item.apartamento.casefold()
            ]
        if condicao:
            term = condicao.strip().casefold()
            items = [item for item in items if (
                not item.condicao.strip() if term == "__unknown__"
                else item.condicao.strip().casefold() == term
            )]
        return items

    def get(self, item_id: str) -> Morador:
        item = self.repository.get(item_id)
        if item is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Morador não encontrado.")
        return item

    def create(self, data: MoradorInput, *, actor: AuthenticatedPrincipal | None = None, request_id: str | None = None) -> Morador:
        self._require_audited_write(actor)
        item = Morador(id=f"mor_shadow_{uuid4().hex}", **data.model_dump())
        if self.audit_sink is not None:
            operation = self._audited_repository("add_audited")
            operation(item, self._audit_event(actor, "create", item.id, request_id), self.audit_sink)
        else:
            self.repository.add(item.id, item)
        return item

    def update(self, item_id: str, data: MoradorInput, *, actor: AuthenticatedPrincipal | None = None, request_id: str | None = None) -> Morador:
        self._require_audited_write(actor)
        values = data.model_dump()
        omitted = {"condicao", "proprietarioNome", "proprietarioTel"} - data.model_fields_set
        if omitted:
            current = self.get(item_id)
            for field in omitted:
                values[field] = getattr(current, field)
        item = Morador(id=item_id, **values)
        if self.audit_sink is not None:
            operation = self._audited_repository("replace_audited")
            operation(item_id, item, self._audit_event(actor, "update", item_id, request_id), self.audit_sink)
        else:
            if not self.repository.exists(item_id):
                raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Morador não encontrado.")
            self.repository.replace(item_id, item)
        return item

    def delete(self, item_id: str, *, actor: AuthenticatedPrincipal | None = None, request_id: str | None = None) -> None:
        self._require_audited_write(actor)
        if self.audit_sink is not None:
            operation = self._audited_repository("delete_audited")
            operation(item_id, self._audit_event(actor, "delete", item_id, request_id), self.audit_sink)
        else:
            if not self.repository.exists(item_id):
                raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Morador não encontrado.")
            self.repository.delete(item_id)

    def import_batch(self, batch: MoradorImportBatch, *, actor: AuthenticatedPrincipal | None = None, request_id: str | None = None) -> int:
        self._require_audited_write(actor)
        if self.audit_sink is not None:
            if os.environ.get("BRAVO_ENABLE_RESIDENT_BATCH_IMPORT", "").strip() != "1":
                raise HTTPException(status_code=503, detail="Importação em lote ainda não habilitada; nenhuma alteração foi aplicada.")
            if not 1 <= len(batch.moradores) <= 500:
                raise HTTPException(status_code=422, detail="Informe de 1 a 500 cadastros por lote.")
            preview = preview_import(batch.moradores, [])
            if preview["pendencias"]:
                raise HTTPException(status_code=409, detail="Lote contém pendências. Corrija o arquivo antes de importar.")
            operation = self._audited_repository("import_batch_audited")
            items = [Morador(id=f"mor_shadow_{uuid4().hex}", **data.model_dump()) for data in batch.moradores]
            events = [self._audit_event(actor, "create", item.id, request_id) for item in items]
            operation(batch.moradores, items, events, self.audit_sink)
            return len(items)
        for data in batch.moradores:
            item = Morador(id=f"mor_import_{uuid4().hex}", **data.model_dump())
            self.repository.add(item.id, item)
        return len(batch.moradores)


moradores_service = MoradoresService()
