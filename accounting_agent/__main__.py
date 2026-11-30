"""Linha de comando: python -m accounting_agent --operacao A"""

from __future__ import annotations

import argparse
import sys

from dotenv import load_dotenv

from .agente import AccountingAgent
from .config import ARQ_LIVRO_DIARIO, ARQ_PLANO_DE_CONTAS, DIR_LOGS, Limites, criar_llm
from .ferramentas import MODOS_DE_FALHA, Contexto, carregar_plano_de_contas
from .log import configurar_log, obter_log

# Operações do desafio. O "esperado" NÃO é usado pelo agente: serve só para
# conferir, depois da execução, se o lançamento gerado bate com o gabarito.
OPERACOES = {
    "A": {
        "texto": "Pagamento do aluguel do escritório referente a novembro de 2026, "
                 "no valor de R$ 2.500,00, por transferência bancária.",
        "esperado": {"debito": "4.1.2", "credito": "1.1.2", "valor": "2500.00"},
    },
    "B": {
        "texto": "Compra de material de escritório à vista, no valor de R$ 480,00, paga em dinheiro.",
        "esperado": {"debito": "4.1.1", "credito": "1.1.1", "valor": "480.00"},
    },
    "C": {
        "texto": "Recebimento de R$ 1.200,00 de um cliente, referente a uma duplicata, "
                 "depositado na conta bancária.",
        "esperado": {"debito": "1.1.2", "credito": "1.1.3", "valor": "1200.00"},
    },
}


def conferir_com_esperado(lancamento: dict, esperado: dict) -> bool:
    return (
        [(p["codigo_conta"], p["valor"]) for p in lancamento["debitos"]] == [(esperado["debito"], esperado["valor"])]
        and [(p["codigo_conta"], p["valor"]) for p in lancamento["creditos"]] == [(esperado["credito"], esperado["valor"])]
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="accounting_agent", description="AccountingAgent 0.4")
    grupo = parser.add_mutually_exclusive_group()
    grupo.add_argument("--operacao", choices=sorted(OPERACOES), default=None, help="Operação do desafio (A, B ou C).")
    grupo.add_argument("--texto", help="Operação contábil em texto livre.")
    parser.add_argument("--simular-falha", choices=MODOS_DE_FALHA, default="nenhuma",
                        help="Injeta falha na consulta ao plano de contas, para demonstrar o tratamento de falhas.")
    parser.add_argument("--max-iteracoes", type=int, help="Sobrescreve MAX_ITERACOES.")
    args = parser.parse_args(argv)

    load_dotenv()
    arquivo_log = configurar_log(DIR_LOGS)
    log = obter_log()

    chave = args.operacao or (None if args.texto else "A")
    operacao = args.texto or OPERACOES[chave]["texto"]

    limites = Limites.do_ambiente()
    if args.max_iteracoes:
        limites = Limites(args.max_iteracoes, limites.max_tentativas_etapa, limites.max_replanos)

    try:
        llm = criar_llm()
    except Exception as exc:
        log.info("Não foi possível iniciar o LLM: %s: %s", type(exc).__name__, exc)
        return 2
    log.info("LLM: %s | falha simulada: %s", getattr(llm, "model_name", None) or getattr(llm, "model", "?"), args.simular_falha)

    contexto = Contexto(
        plano_de_contas=carregar_plano_de_contas(ARQ_PLANO_DE_CONTAS),
        arquivo_diario=ARQ_LIVRO_DIARIO,
        simular_falha=args.simular_falha,
    )
    resultado = AccountingAgent(llm, contexto, limites).executar(operacao)

    if resultado.sucesso and chave:
        confere = conferir_com_esperado(resultado.lancamento, OPERACOES[chave]["esperado"])
        log.info("Conferência com o resultado esperado da operação %s: %s", chave, "CONFERE" if confere else "DIVERGE")
    log.info("Log desta execução salvo em: %s", arquivo_log)
    return 0 if resultado.sucesso else 1


if __name__ == "__main__":
    sys.exit(main())
