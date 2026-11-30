"""Ferramentas (tools) expostas ao LLM por function calling.

Toda ferramenta devolve uma string JSON com "status": "ok" | "erro",
para que o agent loop consiga verificar o resultado com código.
"""

from __future__ import annotations

import json
import unicodedata
from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path
from typing import Optional

from langchain_core.tools import BaseTool, tool
from pydantic import BaseModel, Field

from .validacao import para_decimal, validar_lancamento

GRUPOS_VALIDOS = ("Ativo", "Passivo", "Receita", "Despesa")
MODOS_DE_FALHA = ("nenhuma", "transitoria", "dado_invalido", "permanente")


def _sem_acento(texto: str) -> str:
    normalizado = unicodedata.normalize("NFKD", texto)
    return "".join(c for c in normalizado if not unicodedata.combining(c)).lower().strip()


def carregar_plano_de_contas(arquivo: Path) -> dict[str, dict]:
    """Lê o plano de contas do arquivo de dados e indexa por código."""
    contas = json.loads(arquivo.read_text(encoding="utf-8"))
    return {conta["codigo"]: conta for conta in contas}


@dataclass
class Contexto:
    """Estado compartilhado entre as ferramentas e o agent loop em uma execução."""

    plano_de_contas: dict[str, dict]
    arquivo_diario: Path | None = None
    valor_esperado: Decimal | None = None
    # Injeção de falha, só para demonstrar o tratamento de falhas (nunca altera o resultado):
    #   transitoria   -> a 1ª consulta ao plano de contas lança erro de conexão
    #   dado_invalido -> a 1ª consulta devolve um JSON corrompido
    #   permanente    -> toda consulta ao plano de contas falha
    simular_falha: str = "nenhuma"
    consultas: int = 0
    lancamentos: list[dict] = field(default_factory=list)


class Partida(BaseModel):
    codigo_conta: str = Field(description="Código da conta exatamente como no plano de contas, ex.: '1.1.2'.")
    valor: float = Field(description="Valor da partida em reais, positivo, ex.: 2500.00.")


class EntradaConsulta(BaseModel):
    grupo: Optional[str] = Field(
        default=None,
        description="Filtro opcional por grupo: 'Ativo', 'Passivo', 'Receita' ou 'Despesa'. "
        "Omita para receber o plano de contas completo.",
    )


class EntradaLancamento(BaseModel):
    debitos: list[Partida] = Field(description="Partidas a débito.")
    creditos: list[Partida] = Field(description="Partidas a crédito.")
    historico: str = Field(description="Histórico do lançamento: o que foi a operação, em uma frase.")
    justificativa: str = Field(description="Justificativa curta da escolha das contas de débito e crédito.")
    data_lancamento: Optional[str] = Field(
        default=None, description="Data do lançamento em AAAA-MM-DD. Omita para usar a data de hoje."
    )


def criar_ferramentas(ctx: Contexto) -> list[BaseTool]:
    """Cria as ferramentas ligadas ao contexto desta execução."""

    @tool("consultar_plano_de_contas", args_schema=EntradaConsulta)
    def consultar_plano_de_contas(grupo: Optional[str] = None) -> str:
        """Consulta o plano de contas da empresa. Devolve código, nome e grupo de cada conta.
        É a ÚNICA fonte válida de contas: use antes de montar qualquer lançamento."""
        ctx.consultas += 1
        if ctx.simular_falha == "permanente" or (
            ctx.simular_falha == "transitoria" and ctx.consultas == 1
        ):
            raise ConnectionError("[falha simulada] serviço do plano de contas indisponível")
        if ctx.simular_falha == "dado_invalido" and ctx.consultas == 1:
            return '{"status": "ok", "contas": [{"codigo": "1.1.'  # JSON truncado de propósito

        contas = list(ctx.plano_de_contas.values())
        if grupo:
            validos = {_sem_acento(g): g for g in GRUPOS_VALIDOS}
            if _sem_acento(grupo) not in validos:
                return json.dumps(
                    {"status": "erro", "erros": [f"Grupo '{grupo}' inválido. Use um de {list(GRUPOS_VALIDOS)} ou omita."]},
                    ensure_ascii=False,
                )
            contas = [c for c in contas if c["grupo"] == validos[_sem_acento(grupo)]]
        return json.dumps({"status": "ok", "contas": contas}, ensure_ascii=False)

    @tool("registrar_lancamento", args_schema=EntradaLancamento)
    def registrar_lancamento(
        debitos: list[Partida],
        creditos: list[Partida],
        historico: str,
        justificativa: str,
        data_lancamento: Optional[str] = None,
    ) -> str:
        """Registra no livro diário um lançamento em partidas dobradas.
        O lançamento passa por validação determinística; se for recusado, a resposta
        traz a lista de erros para correção e NADA é gravado."""
        try:
            data_iso = (
                date.fromisoformat(data_lancamento).isoformat() if data_lancamento else date.today().isoformat()
            )
        except ValueError:
            return json.dumps(
                {"status": "erro", "erros": [f"data_lancamento '{data_lancamento}' inválida; use AAAA-MM-DD."]},
                ensure_ascii=False,
            )

        lancamento = {
            "data": data_iso,
            "debitos": [p.model_dump() if isinstance(p, BaseModel) else dict(p) for p in debitos],
            "creditos": [p.model_dump() if isinstance(p, BaseModel) else dict(p) for p in creditos],
            "historico": historico,
            "justificativa": justificativa,
        }
        erros = validar_lancamento(lancamento, ctx.plano_de_contas, ctx.valor_esperado)
        if erros:
            return json.dumps({"status": "erro", "erros": erros}, ensure_ascii=False)

        # Normaliza: valores com 2 casas e nome da conta vindo do plano (não do LLM).
        for lado in ("debitos", "creditos"):
            for partida in lancamento[lado]:
                partida["valor"] = f"{para_decimal(partida['valor']):.2f}"
                partida["conta"] = ctx.plano_de_contas[partida["codigo_conta"]]["conta"]
        lancamento["id"] = len(ctx.lancamentos) + 1
        lancamento["registrado_em"] = datetime.now().isoformat(timespec="seconds")
        ctx.lancamentos.append(lancamento)
        _gravar_no_diario(ctx.arquivo_diario, lancamento)
        return json.dumps({"status": "ok", "lancamento": lancamento}, ensure_ascii=False)

    return [consultar_plano_de_contas, registrar_lancamento]


def _gravar_no_diario(arquivo: Path | None, lancamento: dict) -> None:
    if arquivo is None:
        return
    arquivo.parent.mkdir(parents=True, exist_ok=True)
    diario = json.loads(arquivo.read_text(encoding="utf-8")) if arquivo.exists() else []
    diario.append(lancamento)
    arquivo.write_text(json.dumps(diario, ensure_ascii=False, indent=2), encoding="utf-8")
