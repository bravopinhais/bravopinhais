"""Metadados financeiros opcionais, independentes dos lançamentos legados."""

from datetime import date
from typing import Literal

from pydantic import BaseModel, ConfigDict, model_validator


class FinanceiroMetadata(BaseModel):
    model_config = ConfigDict(extra="forbid")

    competencia: date | None = None
    vencimento: date | None = None
    liquidacao: date | None = None
    situacao: Literal["Pendente", "Liquidado", "Cancelado"] | None = None

    @model_validator(mode="after")
    def validate_dates_and_status(self):
        if self.competencia is not None and self.competencia.day != 1:
            raise ValueError("A competência deve representar o primeiro dia do mês.")
        if self.situacao == "Liquidado" and self.liquidacao is None:
            raise ValueError("Informe a data de liquidação do título.")
        if self.liquidacao is not None and self.situacao != "Liquidado":
            raise ValueError("A data de liquidação exige situação Liquidado.")
        return self
