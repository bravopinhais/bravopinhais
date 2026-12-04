from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from typing import Protocol, Callable, Any
from types import SimpleNamespace


class ListService(Protocol):
    def list(self) -> list: ...


@dataclass(frozen=True)
class DashboardSummary:
    """Resumo agregado de leitura exposto pelo endpoint protegido do Dashboard."""

    total_formas_monetarias: int
    total_contas_plano: int
    total_titulos_financeiros: int
    total_produtos_estoque: int
    estoque_adequado: int
    estoque_critico: int
    estoque_zerado: int
    estoque_excedente: int
    estoque_inativo: int
    estoque_sem_limites: int
    total_moradores: int
    total_fornecedores: int
    total_empregados: int
    total_documentos: int
    total_titulos_receber: int
    total_titulos_pagar: int
    valor_receber: Decimal
    valor_pagar: Decimal
    diferenca_titulos: Decimal
    financeiro_mensal: dict


class DashboardService:
    """Calcula indicadores estritamente a partir dos serviços da mesma instância."""

    def __init__(
        self,
        *,
        formas_monetarias: ListService,
        plano_contas: ListService,
        financeiro: ListService,
        estoque: ListService,
        moradores: ListService,
        fornecedores: ListService,
        empregados: ListService,
        documentos: ListService,
        connection_factory: Callable[[], Any] | None = None,
    ) -> None:
        self._formas_monetarias = formas_monetarias
        self._plano_contas = plano_contas
        self._financeiro = financeiro
        self._estoque = estoque
        self._moradores = moradores
        self._fornecedores = fornecedores
        self._empregados = empregados
        self._documentos = documentos
        self._connection_factory = connection_factory

    def summary(self) -> DashboardSummary:
        if self._connection_factory is not None:
            return self._postgres_summary()
        # Uma leitura por serviço; nenhum dado pessoal ou texto de histórico é retornado.
        formas = self._formas_monetarias.list()
        contas = self._plano_contas.list()
        titulos = self._financeiro.list()
        produtos = self._estoque.list()
        moradores = self._moradores.list()
        fornecedores = self._fornecedores.list()
        empregados = self._empregados.list()
        documentos = self._documentos.list()

        return self._summarize(
            (len(formas), len(contas), len(moradores), len(fornecedores), len(empregados), len(documentos)),
            titulos, produtos,
        )

    def _postgres_summary(self) -> DashboardSummary:
        # A single statement and snapshot; no document, image or personal payloads.
        # Project only the small fields consumed by the existing calculation.
        import json
        from datetime import date
        with self._connection_factory() as connection:
            with connection.cursor() as cursor:
                cursor.execute("""
                    SELECT
                        (SELECT count(*) FROM bravo_shadow.formas_monetarias WHERE excluido_em IS NULL),
                        (SELECT count(*) FROM bravo_shadow.plano_contas WHERE excluido_em IS NULL),
                        (SELECT count(*) FROM bravo_shadow.moradores WHERE excluido_em IS NULL),
                        (SELECT count(*) FROM bravo_shadow.fornecedores WHERE excluido_em IS NULL),
                        (SELECT count(*) FROM bravo_shadow.empregados WHERE excluido_em IS NULL),
                        (SELECT count(*) FROM bravo_shadow.documentos WHERE excluido_em IS NULL),
                        (SELECT coalesce(json_agg(json_build_array(tipo, valor::text, situacao, competencia, liquidacao)), '[]'::json)::text FROM bravo_shadow.financeiro),
                        (SELECT coalesce(json_agg(json_build_array(quantidade, minimo, maximo, status)), '[]'::json)::text FROM bravo_shadow.estoque WHERE excluido_em IS NULL)
                """)
                row = cursor.fetchone()
        titulos = [SimpleNamespace(tipo=t, valor=Decimal(v), situacao=s,
                    competencia=date.fromisoformat(c) if c else None,
                    liquidacao=date.fromisoformat(l) if l else None)
                   for t, v, s, c, l in json.loads(row[6])]
        produtos = [SimpleNamespace(quantidade=q, minimo=mn, maximo=mx, status=s)
                    for q, mn, mx, s in json.loads(row[7])]
        return self._summarize(row[:6], titulos, produtos)

    @staticmethod
    def _summarize(counts, titulos, produtos) -> DashboardSummary:
        formas, contas, moradores, fornecedores, empregados, documentos = counts
        receber = [item for item in titulos if item.tipo == "Receber"]
        pagar = [item for item in titulos if item.tipo == "Pagar"]
        valor_receber = sum((item.valor for item in receber), Decimal("0.00"))
        valor_pagar = sum((item.valor for item in pagar), Decimal("0.00"))

        stock = dict.fromkeys(("adequado", "critico", "zerado", "excedente",
                               "inativo", "sem_limites"), 0)
        for product in produtos:
            q, minimum, maximum = product.quantidade, product.minimo, product.maximo
            if product.status == "Inativo":
                level = "inativo"
            elif q == 0:
                level = "zerado"
            elif minimum > 0 and q < minimum:
                level = "critico"
            elif maximum > 0 and q > maximum:
                level = "excedente"
            elif minimum <= 0 or maximum <= 0 or minimum > maximum:
                level = "sem_limites"
            else:
                level = "adequado"
            stock[level] += 1

        monthly = {}
        for mode, field in (("competencia", "competencia"), ("liquidacao", "liquidacao")):
            values = {}
            omitted = 0
            for item in titulos:
                state = getattr(item, "situacao", None)
                if item.tipo not in ("Receber", "Pagar"):
                    continue
                if mode == "competencia" and state == "Cancelado":
                    continue
                if mode == "liquidacao" and state != "Liquidado":
                    continue
                day = getattr(item, field, None)
                if day is None:
                    omitted += 1
                    continue
                month = day.strftime("%Y-%m")
                entry = values.setdefault(month, {"mes": month, "receber": Decimal("0.00"), "pagar": Decimal("0.00")})
                entry[item.tipo.lower()] += item.valor
            keys = sorted(values)
            monthly[mode] = {"meses": [values[key] for key in keys[-24:]],
                             "sem_data": omitted, "meses_omitidos": max(0, len(keys) - 24)}

        return DashboardSummary(
            total_formas_monetarias=formas,
            total_contas_plano=contas,
            total_titulos_financeiros=len(titulos),
            total_produtos_estoque=len(produtos),
            **{f"estoque_{key}": value for key, value in stock.items()},
            total_moradores=moradores,
            total_fornecedores=fornecedores,
            total_empregados=empregados,
            total_documentos=documentos,
            total_titulos_receber=len(receber),
            total_titulos_pagar=len(pagar),
            valor_receber=valor_receber,
            valor_pagar=valor_pagar,
            diferenca_titulos=valor_receber - valor_pagar,
            financeiro_mensal=monthly,
        )
