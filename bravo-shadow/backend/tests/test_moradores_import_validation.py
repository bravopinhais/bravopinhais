import pytest

from app.modules.moradores.import_validation import preview_import
from app.modules.moradores.schemas import Morador, MoradorImport


def row(name, block="1", apartment="101"):
    return MoradorImport(bloco=block, apartamento=apartment, nome=name)


def test_preview_flags_duplicates_without_blocking_distinct_residents_in_same_unit():
    original = Morador(id="existing", bloco="1", apartamento="101", nome="Pessoa A")
    incoming = [row(" PESSOA A "), row("Pessoa B"), row("pessoa   b"), row("Pessoa A", apartment="102")]
    preview = preview_import(incoming, [original])
    assert preview["total"] == 4
    assert preview["novos"] == 2
    assert preview["pendencias"] == 2
    assert [entry["situacao"] for entry in preview["linhas"]] == [
        "possivel_duplicado_existente", "novo", "duplicado_no_lote", "novo",
    ]
    assert all(set(entry) == {"linha", "situacao"} for entry in preview["linhas"])
    assert original.nome == "Pessoa A"


def test_preview_rejects_implicit_legacy_defaults():
    result = preview_import([MoradorImport(apartamento="101")], [])
    assert result["linhas"][0]["situacao"] == "dados_obrigatorios_ausentes"


def test_preview_limits_batch_size():
    with pytest.raises(ValueError):
        preview_import([row("Pessoa A")] * 501, [])
