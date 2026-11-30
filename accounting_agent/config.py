"""Configuração lida de variáveis de ambiente (.env). Nenhum segredo fica no código."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
ARQ_PLANO_DE_CONTAS = RAIZ / "data" / "plano_de_contas.json"
ARQ_LIVRO_DIARIO = RAIZ / "saida" / "livro_diario.json"
DIR_LOGS = RAIZ / "logs"


@dataclass(frozen=True)
class Limites:
    """Limites do agent loop."""

    max_iteracoes: int = 10        # teto de chamadas ao LLM no loop de execução
    max_tentativas_etapa: int = 2  # tentativas por etapa antes de replanejar
    max_replanos: int = 1          # quantas vezes o plano pode ser ajustado

    @classmethod
    def do_ambiente(cls) -> "Limites":
        return cls(
            max_iteracoes=int(os.getenv("MAX_ITERACOES", "10")),
            max_tentativas_etapa=int(os.getenv("MAX_TENTATIVAS_ETAPA", "2")),
            max_replanos=int(os.getenv("MAX_REPLANOS", "1")),
        )


def criar_llm():
    """Instancia o LLM real via LangChain a partir de LLM_MODEL ("provedor:modelo")."""
    from langchain.chat_models import init_chat_model

    modelo = os.getenv("LLM_MODEL", "").strip()
    if not modelo:
        raise RuntimeError(
            "Defina LLM_MODEL no arquivo .env (ex.: openai:<modelo>). Veja .env.example."
        )
    parametros = {}
    temperatura = os.getenv("LLM_TEMPERATURE", "").strip()
    if temperatura:
        parametros["temperature"] = float(temperatura)
    # Evita que uma chamada lenta ao provedor trave o agente indefinidamente.
    parametros["timeout"] = float(os.getenv("LLM_TIMEOUT", "60"))
    parametros["max_retries"] = int(os.getenv("LLM_MAX_RETRIES", "2"))
    return init_chat_model(modelo, **parametros)
