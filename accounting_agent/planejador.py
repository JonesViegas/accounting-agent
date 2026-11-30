"""Planning: o LLM gera um plano ESTRUTURADO (lista ordenada) antes de qualquer ação."""

from __future__ import annotations

from typing import Literal

from langchain_core.messages import HumanMessage, SystemMessage
from pydantic import BaseModel, Field

from .log import obter_log

PROMPT_PLANEJADOR = """Você é o planejador do AccountingAgent, um agente contábil.
Sua tarefa é APENAS planejar; você não executa nada e não escolhe contas agora.

Dada uma operação contábil em texto livre, produza um plano curto (3 a 6 etapas),
em ordem de execução, que termine com o lançamento registrado em partidas dobradas.

Ferramentas que o executor terá:
- consultar_plano_de_contas(grupo opcional): devolve as contas existentes (código, nome, grupo).
  Você NÃO conhece o plano de contas; ele só pode ser obtido por esta ferramenta.
- registrar_lancamento(debitos, creditos, historico, justificativa, data_lancamento opcional):
  valida (débitos = créditos, contas existentes) e grava o lançamento.

Regras do plano:
- O plano de contas deve ser consultado antes de escolher contas.
- Cada etapa indica a ferramenta que usa, ou "nenhuma" se for uma etapa de análise.
- Use no máximo UMA etapa com registrar_lancamento, e ela vem depois da análise.
- Não inclua etapas que dependam de ferramentas que não existem."""


class Etapa(BaseModel):
    numero: int = Field(description="Posição da etapa no plano, começando em 1.")
    descricao: str = Field(description="O que fazer nesta etapa, de forma objetiva.")
    ferramenta: Literal["consultar_plano_de_contas", "registrar_lancamento", "nenhuma"] = Field(
        description="Ferramenta usada na etapa, ou 'nenhuma' para etapa de análise."
    )


class Plano(BaseModel):
    objetivo: str = Field(description="Objetivo do plano em uma frase.")
    etapas: list[Etapa] = Field(description="Etapas em ordem de execução.")


def _renumerar(plano: Plano) -> Plano:
    for posicao, etapa in enumerate(plano.etapas, start=1):
        etapa.numero = posicao
    return plano


def gerar_plano(llm, operacao: str) -> Plano:
    """Gera o plano inicial. Levanta exceção se o LLM não devolver um plano utilizável."""
    planejador = llm.with_structured_output(Plano)
    plano = planejador.invoke(
        [SystemMessage(PROMPT_PLANEJADOR), HumanMessage(f"Operação contábil: {operacao}")]
    )
    return _checar(plano)


def replanejar(llm, operacao: str, plano_atual: Plano, situacao: str) -> Plano:
    """Ajusta o plano depois de uma falha, informando ao LLM o que deu errado."""
    planejador = llm.with_structured_output(Plano)
    plano = planejador.invoke(
        [
            SystemMessage(PROMPT_PLANEJADOR),
            HumanMessage(
                f"Operação contábil: {operacao}\n\n"
                f"O plano anterior não chegou ao fim:\n{formatar_plano(plano_atual)}\n\n"
                f"O que aconteceu: {situacao}\n\n"
                "Gere um NOVO plano, apenas com o que ainda falta fazer, contornando o problema."
            ),
        ]
    )
    return _checar(plano)


def _checar(plano) -> Plano:
    if not isinstance(plano, Plano) or not plano.etapas:
        raise ValueError("o LLM não devolveu um plano com etapas")
    return _renumerar(plano)


def formatar_plano(plano: Plano) -> str:
    return "\n".join(f"  {e.numero}. {e.descricao} [ferramenta: {e.ferramenta}]" for e in plano.etapas)


def registrar_plano_no_log(plano: Plano, titulo: str = "PLANO GERADO") -> None:
    log = obter_log()
    log.info("%s - objetivo: %s", titulo, plano.objetivo)
    for etapa in plano.etapas:
        log.info("  etapa %d: %s [ferramenta: %s]", etapa.numero, etapa.descricao, etapa.ferramenta)
