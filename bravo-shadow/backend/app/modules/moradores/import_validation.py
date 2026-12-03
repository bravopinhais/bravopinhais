"""Prévia de importação sem gravação nem exposição de dados pessoais."""

import unicodedata


def _normalized(value: str) -> str:
    return " ".join(unicodedata.normalize("NFKC", value).casefold().split())


def _key(item) -> tuple[str, str, str]:
    return tuple(_normalized(value) for value in (item.bloco, item.apartamento, item.nome))


def preview_import(incoming, existing) -> dict:
    if len(incoming) > 500:
        raise ValueError("Limite de 500 cadastros por lote.")
    known = {_key(item) for item in existing}
    seen = set()
    results = []
    for index, item in enumerate(incoming, start=1):
        key = _key(item)
        if not all(key) or "bloco" not in item.model_fields_set or "nome" not in item.model_fields_set:
            status = "dados_obrigatorios_ausentes"
        elif key in seen:
            status = "duplicado_no_lote"
        elif key in known:
            status = "possivel_duplicado_existente"
        else:
            status = "novo"
        seen.add(key)
        results.append({"linha": index, "situacao": status})
    return {
        "total": len(results),
        "novos": sum(row["situacao"] == "novo" for row in results),
        "pendencias": sum(row["situacao"] != "novo" for row in results),
        "linhas": results,
    }
