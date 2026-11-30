"""Agent loop do AccountingAgent 0.4: planejar -> executar com ferramentas -> validar.

Fluxo:
  1. PLANEJAR  - o LLM gera um plano estruturado (lista de etapas), registrado no log.
  2. EXECUTAR  - o código percorre o plano; a cada iteração o LLM executa uma etapa,
                 chamando ferramentas por function calling.
  3. VALIDAR   - código determinístico confere o lançamento (dentro da ferramenta de
                 registro e de novo ao final).

Critérios de encerramento do loop:
  - SUCESSO: um lançamento foi registrado e passou na validação determinística;
  - FALHA: limite máximo de iterações atingido;
  - FALHA: uma etapa esgotou as tentativas e não há mais replanejamento disponível;
  - FALHA: o plano acabou sem lançamento e não há mais replanejamento disponível.
Em nenhum caso de falha o agente devolve um lançamento: ele encerra com mensagem clara.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field

from langchain_core.messages import AIMessage, HumanMessage, SystemMessage, ToolMessage

from .config import Limites
from .ferramentas import Contexto, criar_ferramentas
from .log import obter_log
from .planejador import Plano, formatar_plano, gerar_plano, registrar_plano_no_log, replanejar
from .validacao import extrair_valor_da_operacao, validar_lancamento

PROMPT_EXECUTOR = """Você é o executor do AccountingAgent, um agente contábil.
Você recebe uma operação contábil e um plano. A cada mensagem eu indico UMA etapa do plano;
execute somente essa etapa.

Regras:
- Etapa com ferramenta: chame a ferramenta indicada (function calling).
- Etapa de análise (ferramenta "nenhuma"): responda em texto curto, sem chamar ferramenta.
- Use apenas contas devolvidas por consultar_plano_de_contas. Nunca invente conta ou código.
- Nunca invente o resultado de uma ferramenta. Se ela falhar, tente de novo quando eu pedir.
- Use o valor exato informado na operação.
- Partidas dobradas: total de débitos = total de créditos.
- Natureza das contas: Ativo e Despesa aumentam a débito e diminuem a crédito;
  Passivo e Receita aumentam a crédito e diminuem a débito.
- Se registrar_lancamento recusar o lançamento, corrija exatamente os erros apontados.
- Se nenhuma conta do plano de contas servir para a operação, diga isso em texto e não registre."""


@dataclass
class Resultado:
    status: str                      # "SUCESSO" | "FALHA"
    motivo: str
    operacao: str
    iteracoes: int
    planos: list[Plano] = field(default_factory=list)   # plano inicial + ajustes
    lancamento: dict | None = None

    @property
    def sucesso(self) -> bool:
        return self.status == "SUCESSO"


def _texto(mensagem: AIMessage) -> str:
    conteudo = mensagem.content
    if isinstance(conteudo, str):
        return conteudo.strip()
    return " ".join(b.get("text", "") for b in conteudo if isinstance(b, dict)).strip()


def _erro_json(mensagem: str) -> str:
    return json.dumps({"status": "erro", "erros": [mensagem]}, ensure_ascii=False)


class AccountingAgent:
    def __init__(self, llm, contexto: Contexto, limites: Limites | None = None):
        self.llm = llm
        self.ctx = contexto
        self.limites = limites or Limites()
        self.ferramentas = {f.name: f for f in criar_ferramentas(contexto)}
        self.llm_com_ferramentas = llm.bind_tools(list(self.ferramentas.values()))
        self.log = obter_log()

    # ------------------------------------------------------------------ ferramentas
    def _executar_ferramenta(self, chamada: dict) -> tuple[bool, str]:
        """Executa uma tool call e VERIFICA o retorno. Devolve (ok, conteúdo para o LLM).

        Falha de ferramenta nunca derruba o agente nem vira resultado inventado:
        exceção, JSON ilegível e payload fora do contrato viram um erro explícito.
        """
        nome, argumentos = chamada["name"], chamada.get("args") or {}
        self.log.info("  FERRAMENTA -> %s(%s)", nome, json.dumps(argumentos, ensure_ascii=False))

        if nome not in self.ferramentas:
            return False, _erro_json(f"Ferramenta '{nome}' não existe. Disponíveis: {list(self.ferramentas)}.")
        if nome == "registrar_lancamento" and self.ctx.lancamentos:
            return False, _erro_json("Já existe um lançamento registrado nesta execução; não registre outro.")

        try:
            bruto = self.ferramentas[nome].invoke(argumentos)
        except Exception as exc:  # falha da ferramenta (rede, argumentos inválidos etc.)
            return False, _erro_json(f"A ferramenta falhou: {type(exc).__name__}: {exc}")

        try:
            dados = json.loads(bruto)
        except (TypeError, json.JSONDecodeError):
            return False, _erro_json("A ferramenta devolveu um dado inválido (JSON ilegível); resultado descartado.")
        if not isinstance(dados, dict) or dados.get("status") not in ("ok", "erro"):
            return False, _erro_json("A ferramenta devolveu um dado fora do formato esperado; resultado descartado.")
        if dados["status"] == "erro":
            return False, bruto
        if nome == "consultar_plano_de_contas":
            contas = dados.get("contas")
            if not isinstance(contas, list) or not contas or not all(
                isinstance(c, dict) and {"codigo", "conta", "grupo"} <= c.keys() for c in contas
            ):
                return False, _erro_json("O plano de contas veio vazio ou incompleto; resultado descartado.")
        return True, bruto

    # ------------------------------------------------------------------ loop
    def executar(self, operacao: str) -> Resultado:
        log, lim = self.log, self.limites
        log.info("=" * 78)
        log.info("ACCOUNTINGAGENT 0.4 - INÍCIO")
        log.info("OPERAÇÃO: %s", operacao)
        self.ctx.valor_esperado = extrair_valor_da_operacao(operacao)
        log.info("Valor extraído do texto por código (regex): %s", self.ctx.valor_esperado)
        log.info(
            "Limites: max_iteracoes=%d, max_tentativas_etapa=%d, max_replanos=%d",
            lim.max_iteracoes, lim.max_tentativas_etapa, lim.max_replanos,
        )
        resultado = Resultado(status="FALHA", motivo="", operacao=operacao, iteracoes=0)

        # ---- 1. PLANEJAR (antes de qualquer ação) ----
        log.info("-" * 78)
        log.info("FASE 1 - PLANEJAMENTO")
        plano = None
        for tentativa in (1, 2):
            try:
                plano = gerar_plano(self.llm, operacao)
                break
            except Exception as exc:
                log.info("  Falha ao gerar o plano (tentativa %d/2): %s: %s", tentativa, type(exc).__name__, exc)
        if plano is None:
            return self._encerrar(resultado, "FALHA", "Não foi possível gerar um plano; nada foi executado.")
        resultado.planos.append(plano)
        registrar_plano_no_log(plano)

        # ---- 2. EXECUTAR o plano em loop ----
        log.info("-" * 78)
        log.info("FASE 2 - EXECUÇÃO (agent loop)")
        mensagens = [
            SystemMessage(PROMPT_EXECUTOR),
            HumanMessage(f"Operação contábil: {operacao}\n\nPlano a executar:\n{formatar_plano(plano)}"),
        ]
        etapas = plano.etapas
        indice = 0            # etapa atual do plano
        falhas_na_etapa = 0
        replanos = 0
        aviso = ""            # contexto da falha anterior, entregue ao LLM na instrução seguinte
        ultima_falha = ""

        while True:
            # critério de encerramento: sucesso
            if self.ctx.lancamentos:
                break

            # o plano acabou sem lançamento, ou a etapa esgotou as tentativas -> ajustar o plano
            esgotou = falhas_na_etapa >= lim.max_tentativas_etapa
            if indice >= len(etapas) or esgotou:
                situacao = (
                    f"a etapa {etapas[indice].numero} ('{etapas[indice].descricao}') falhou "
                    f"{falhas_na_etapa} vez(es). Última falha: {ultima_falha}"
                    if esgotou
                    else "todas as etapas foram percorridas, mas nenhum lançamento foi registrado. "
                    f"Última ocorrência: {ultima_falha or 'nenhuma falha de ferramenta'}"
                )
                if replanos >= lim.max_replanos:
                    return self._encerrar(
                        resultado, "FALHA",
                        f"Execução encerrada sem lançamento: {situacao}. "
                        "Limite de replanejamento atingido; nenhum resultado foi inventado.",
                    )
                if resultado.iteracoes >= lim.max_iteracoes:
                    return self._encerrar(resultado, "FALHA", self._msg_limite(ultima_falha))
                replanos += 1
                log.info("  REPLANEJAMENTO %d/%d - motivo: %s", replanos, lim.max_replanos, situacao)
                try:
                    plano = replanejar(self.llm, operacao, plano, situacao)
                except Exception as exc:
                    return self._encerrar(
                        resultado, "FALHA",
                        f"Falha ao ajustar o plano ({type(exc).__name__}: {exc}) depois de: {situacao}",
                    )
                resultado.planos.append(plano)
                registrar_plano_no_log(plano, titulo="PLANO AJUSTADO")
                etapas, indice, falhas_na_etapa = plano.etapas, 0, 0
                aviso = f"O plano foi ajustado. Novo plano:\n{formatar_plano(plano)}\n\n"
                continue

            # critério de encerramento: limite máximo de iterações
            if resultado.iteracoes >= lim.max_iteracoes:
                return self._encerrar(resultado, "FALHA", self._msg_limite(ultima_falha))

            resultado.iteracoes += 1
            etapa = etapas[indice]
            log.info(
                "ITERAÇÃO %d/%d - etapa %d/%d: %s [ferramenta: %s]",
                resultado.iteracoes, lim.max_iteracoes, etapa.numero, len(etapas), etapa.descricao, etapa.ferramenta,
            )
            instrucao = HumanMessage(
                f"{aviso}Execute agora a etapa {etapa.numero}: {etapa.descricao} "
                f"(ferramenta prevista: {etapa.ferramenta})."
            )
            aviso = ""

            try:
                resposta = self.llm_com_ferramentas.invoke(mensagens + [instrucao])
            except Exception as exc:  # falha do próprio LLM (rede, limite de uso etc.)
                falhas_na_etapa += 1
                ultima_falha = f"erro ao chamar o LLM: {type(exc).__name__}: {exc}"
                log.info("  FALHA -> %s", ultima_falha)
                continue
            mensagens += [instrucao, resposta]

            chamadas = getattr(resposta, "tool_calls", None) or []
            texto = _texto(resposta)
            if texto:
                log.info("  LLM: %s", texto)

            if not chamadas:
                if etapa.ferramenta == "nenhuma":
                    indice, falhas_na_etapa = indice + 1, 0
                else:
                    falhas_na_etapa += 1
                    ultima_falha = (
                        f"a etapa previa a ferramenta {etapa.ferramenta}, que não foi chamada. "
                        f"Resposta do LLM: {texto or '(vazia)'}"
                    )
                    log.info("  FALHA -> %s", ultima_falha)
                    aviso = (
                        f"Na tentativa anterior você não chamou a ferramenta {etapa.ferramenta}. "
                        "Chame-a agora, ou explique em texto por que é impossível.\n\n"
                    )
                continue

            tudo_ok = True
            for chamada in chamadas:
                ok, conteudo = self._executar_ferramenta(chamada)
                log.info("  RESULTADO <- [%s] %s", "ok" if ok else "FALHA", conteudo)
                mensagens.append(ToolMessage(content=conteudo, tool_call_id=chamada["id"], name=chamada["name"]))
                if not ok:
                    tudo_ok = False
                    ultima_falha = f"{chamada['name']}: {conteudo}"

            if tudo_ok:
                indice, falhas_na_etapa = indice + 1, 0
            else:
                falhas_na_etapa += 1
                log.info(
                    "  Etapa %d falhou (%d/%d tentativas).",
                    etapa.numero, falhas_na_etapa, lim.max_tentativas_etapa,
                )
                aviso = "A tentativa anterior desta etapa falhou (veja o retorno da ferramenta). Tente novamente, corrigindo o problema.\n\n"

        # ---- 3. VALIDAR de novo, de forma independente, antes de entregar ----
        log.info("-" * 78)
        log.info("FASE 3 - VALIDAÇÃO DETERMINÍSTICA FINAL")
        lancamento = self.ctx.lancamentos[-1]
        erros = validar_lancamento(lancamento, self.ctx.plano_de_contas, self.ctx.valor_esperado)
        total_d = sum(float(p["valor"]) for p in lancamento["debitos"])
        total_c = sum(float(p["valor"]) for p in lancamento["creditos"])
        log.info("  Total débitos = %.2f | Total créditos = %.2f | contas existem no plano: %s",
                 total_d, total_c, "sim" if not any("não existe" in e for e in erros) else "NÃO")
        if erros:
            return self._encerrar(resultado, "FALHA", "Lançamento reprovado na validação final: " + " ".join(erros))
        resultado.lancamento = lancamento
        return self._encerrar(resultado, "SUCESSO", "Lançamento registrado e validado (débitos = créditos; contas existentes).")

    # ------------------------------------------------------------------ apoio
    def _msg_limite(self, ultima_falha: str) -> str:
        return (
            f"Limite máximo de {self.limites.max_iteracoes} iterações atingido sem lançamento registrado. "
            f"Última ocorrência: {ultima_falha or 'nenhuma falha registrada'}. Nenhum resultado foi inventado."
        )

    def _encerrar(self, resultado: Resultado, status: str, motivo: str) -> Resultado:
        resultado.status, resultado.motivo = status, motivo
        self.log.info("-" * 78)
        self.log.info("ENCERRAMENTO: %s após %d iteração(ões) - %s", status, resultado.iteracoes, motivo)
        if resultado.lancamento:
            for linha in formatar_lancamento(resultado.lancamento).splitlines():
                self.log.info(linha)
        self.log.info("=" * 78)
        return resultado


def formatar_lancamento(lancamento: dict) -> str:
    linhas = [f"LANÇAMENTO Nº {lancamento.get('id', '-')} - data {lancamento['data']}"]
    for partida in lancamento["debitos"]:
        linhas.append(f"  D - {partida['codigo_conta']} {partida.get('conta', '')}  R$ {partida['valor']}")
    for partida in lancamento["creditos"]:
        linhas.append(f"  C - {partida['codigo_conta']} {partida.get('conta', '')}  R$ {partida['valor']}")
    linhas.append(f"  Histórico: {lancamento['historico']}")
    linhas.append(f"  Justificativa: {lancamento['justificativa']}")
    return "\n".join(linhas)
