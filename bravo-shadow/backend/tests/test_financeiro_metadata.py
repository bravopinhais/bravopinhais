from datetime import date

import pytest
from pydantic import ValidationError

from app.modules.financeiro.metadata import FinanceiroMetadata


def test_legacy_metadata_does_not_infer_dates_or_status():
    assert FinanceiroMetadata().model_dump() == {
        "competencia": None, "vencimento": None,
        "liquidacao": None, "situacao": None,
    }


def test_pending_title_accepts_competence_and_due_date():
    metadata = FinanceiroMetadata(
        competencia="2026-12-01", vencimento="2026-12-10",
        situacao="Pendente",
    )
    assert metadata.competencia == date(2026, 12, 1)
    assert metadata.vencimento == date(2026, 12, 10)
    assert metadata.liquidacao is None


def test_settled_title_requires_actual_settlement_date():
    metadata = FinanceiroMetadata(situacao="Liquidado", liquidacao="2026-12-01")
    assert metadata.liquidacao == date(2026, 12, 1)


@pytest.mark.parametrize("payload", [
    {"competencia": "2026-12-15"},
    {"vencimento": "2026-02-30"},
    {"situacao": "Liquidado"},
    {"situacao": "Cancelado", "liquidacao": "2026-12-01"},
    {"situacao": "Pendente", "liquidacao": "2026-12-01"},
    {"liquidacao": "2026-12-01"},
    {"situacao": "Vencido"},
    {"unknown": True},
])
def test_invalid_financial_metadata_is_rejected(payload):
    with pytest.raises(ValidationError):
        FinanceiroMetadata(**payload)
