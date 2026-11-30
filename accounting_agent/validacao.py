"""Validação DETERMINÍSTICA do lançamento.

Princípio do curso: não use um agente quando uma função determinística resolve.
Nada aqui chama LLM: partidas dobradas e existência de contas são regras fixas.
"""

from __future__ import annotations

import re
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation

CENTAVO = Decimal("0.01")
_RE_VALOR = re.compile(r"R\$\s*(\d{1,3}(?:\.\d{3})+(?:,\d{2})?|\d+(?:,\d{2})?)")


def para_decimal(valor) -> Decimal:
    """Converte número vindo do LLM (float/str/int) em Decimal com 2 casas."""
    try:
        return Decimal(str(valor)).quantize(CENTAVO, rounding=ROUND_HALF_UP)
    except (InvalidOperation, ValueError) as exc:
        raise ValueError(f"valor monetário inválido: {valor!r}") from exc


def extrair_valor_da_operacao(texto: str) -> Decimal | None:
    """Extrai o valor em reais do texto livre (ex.: 'R$ 2.500,00').

    Só devolve um valor quando o texto traz exatamente um valor distinto;
    caso contrário devolve None e a conferência de valor é dispensada.
    """
    encontrados = {
        para_decimal(m.replace(".", "").replace(",", ".")) for m in _RE_VALOR.findall(texto)
    }
    return encontrados.pop() if len(encontrados) == 1 else None


def validar_lancamento(
    lancamento: dict,
    contas_do_plano: dict[str, dict],
    valor_esperado: Decimal | None = None,
) -> list[str]:
    """Devolve a lista de erros do lançamento. Lista vazia = lançamento válido.

    Regras:
      1. há pelo menos um débito e um crédito;
      2. toda conta usada existe no plano de contas;
      3. todo valor é maior que zero;
      4. total de débitos == total de créditos (partidas dobradas);
      5. a mesma conta não aparece no débito e no crédito;
      6. histórico e justificativa preenchidos;
      7. (se informado) o total confere com o valor da operação.
    """
    erros: list[str] = []
    debitos = lancamento.get("debitos") or []
    creditos = lancamento.get("creditos") or []

    if not debitos:
        erros.append("O lançamento não tem nenhuma partida a débito.")
    if not creditos:
        erros.append("O lançamento não tem nenhuma partida a crédito.")

    totais = {"débito": Decimal("0"), "crédito": Decimal("0")}
    for lado, partidas in (("débito", debitos), ("crédito", creditos)):
        for partida in partidas:
            codigo = str(partida.get("codigo_conta", "")).strip()
            if codigo not in contas_do_plano:
                erros.append(f"Conta '{codigo}' ({lado}) não existe no plano de contas.")
            try:
                valor = para_decimal(partida.get("valor"))
            except ValueError as exc:
                erros.append(f"Partida a {lado} na conta '{codigo}': {exc}.")
                continue
            if valor <= 0:
                erros.append(f"Partida a {lado} na conta '{codigo}' tem valor não positivo ({valor}).")
            totais[lado] += valor

    if debitos and creditos and totais["débito"] != totais["crédito"]:
        erros.append(
            f"Partidas dobradas violadas: débitos somam {totais['débito']} "
            f"e créditos somam {totais['crédito']}."
        )

    em_comum = {str(p.get("codigo_conta")) for p in debitos} & {
        str(p.get("codigo_conta")) for p in creditos
    }
    if em_comum:
        erros.append(f"A mesma conta aparece a débito e a crédito: {sorted(em_comum)}.")

    if not str(lancamento.get("historico", "")).strip():
        erros.append("Histórico não preenchido.")
    if not str(lancamento.get("justificativa", "")).strip():
        erros.append("Justificativa não preenchida.")

    if valor_esperado is not None and debitos and totais["débito"] != valor_esperado:
        erros.append(
            f"O total do lançamento ({totais['débito']}) difere do valor informado "
            f"na operação ({valor_esperado})."
        )
    return erros
