"""Log de cada passo (plano, ferramenta, resultado) no terminal e em arquivo."""

from __future__ import annotations

import logging
import sys
from datetime import datetime
from pathlib import Path

NOME = "accounting_agent"


def configurar_log(dir_logs: Path | None = None) -> Path | None:
    """Configura o logger. Retorna o caminho do arquivo de log (evidência de execução)."""
    logger = logging.getLogger(NOME)
    logger.setLevel(logging.INFO)
    logger.handlers.clear()
    logger.propagate = False
    formato = logging.Formatter("%(asctime)s | %(message)s", datefmt="%Y-%m-%d %H:%M:%S")

    console = logging.StreamHandler(sys.stdout)
    console.setFormatter(formato)
    logger.addHandler(console)

    if dir_logs is None:
        return None
    dir_logs.mkdir(parents=True, exist_ok=True)
    arquivo = dir_logs / f"execucao_{datetime.now():%Y%m%d_%H%M%S}.log"
    em_arquivo = logging.FileHandler(arquivo, encoding="utf-8")
    em_arquivo.setFormatter(formato)
    logger.addHandler(em_arquivo)
    return arquivo


def obter_log() -> logging.Logger:
    return logging.getLogger(NOME)
