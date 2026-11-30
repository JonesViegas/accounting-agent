from decimal import Decimal
from pathlib import Path

from accounting_agent.ferramentas import carregar_plano_de_contas
from accounting_agent.validacao import extrair_valor_da_operacao, validar_lancamento

PLANO = carregar_plano_de_contas(Path(__file__).resolve().parent.parent / "data" / "plano_de_contas.json")


def lanc(debitos, creditos, historico="Pagamento de aluguel", justificativa="Despesa paga via banco"):
    return {
        "debitos": [{"codigo_conta": c, "valor": v} for c, v in debitos],
        "creditos": [{"codigo_conta": c, "valor": v} for c, v in creditos],
        "historico": historico,
        "justificativa": justificativa,
    }


def test_lancamento_valido():
    assert validar_lancamento(lanc([("4.1.2", 2500)], [("1.1.2", 2500)]), PLANO, Decimal("2500.00")) == []


def test_debito_diferente_de_credito():
    erros = validar_lancamento(lanc([("4.1.2", 2500)], [("1.1.2", 2000)]), PLANO)
    assert any("Partidas dobradas" in e for e in erros)


def test_conta_inexistente():
    erros = validar_lancamento(lanc([("9.9.9", 100)], [("1.1.2", 100)]), PLANO)
    assert any("não existe" in e for e in erros)


def test_valor_nao_positivo_e_sem_partidas():
    assert any("não positivo" in e for e in validar_lancamento(lanc([("4.1.2", 0)], [("1.1.2", 0)]), PLANO))
    assert any("nenhuma partida a crédito" in e for e in validar_lancamento(lanc([("4.1.2", 10)], []), PLANO))


def test_mesma_conta_nos_dois_lados_e_campos_vazios():
    erros = validar_lancamento(lanc([("1.1.2", 10)], [("1.1.2", 10)], historico=" ", justificativa=""), PLANO)
    assert any("mesma conta" in e for e in erros)
    assert any("Histórico" in e for e in erros) and any("Justificativa" in e for e in erros)


def test_valor_diferente_do_texto():
    erros = validar_lancamento(lanc([("4.1.2", 250)], [("1.1.2", 250)]), PLANO, Decimal("2500.00"))
    assert any("difere do valor" in e for e in erros)


def test_centavos_em_float_nao_quebram_a_soma():
    assert validar_lancamento(lanc([("4.1.1", 0.1), ("4.1.2", 0.2)], [("1.1.1", 0.3)]), PLANO) == []


def test_extrair_valor():
    assert extrair_valor_da_operacao("no valor de R$ 2.500,00, por transferência") == Decimal("2500.00")
    assert extrair_valor_da_operacao("valor de R$ 480,00, paga") == Decimal("480.00")
    assert extrair_valor_da_operacao("Recebimento de R$ 1.200,00 de um cliente") == Decimal("1200.00")
    assert extrair_valor_da_operacao("R$2500,00") == Decimal("2500.00")
    assert extrair_valor_da_operacao("sem valor") is None
    assert extrair_valor_da_operacao("R$ 100,00 e R$ 50,00") is None
