"""Testes do agent loop com um LLM roteirizado.

ATENÇÃO: o LLM falso existe só para testar o LOOP (limites, falhas, replanejamento)
de forma reproduzível e sem custo. A entrega do desafio roda com LLM real
(python -m accounting_agent), nunca com este roteiro.
"""

from pathlib import Path

from langchain_core.messages import AIMessage
from langchain_core.runnables import RunnableLambda

from accounting_agent.agente import AccountingAgent
from accounting_agent.config import Limites
from accounting_agent.ferramentas import Contexto, carregar_plano_de_contas
from accounting_agent.log import configurar_log
from accounting_agent.planejador import Etapa, Plano

RAIZ = Path(__file__).resolve().parent.parent
OPERACAO_A = (
    "Pagamento do aluguel do escritório referente a novembro de 2026, "
    "no valor de R$ 2.500,00, por transferência bancária."
)
configurar_log(None)


def plano_padrao():
    return Plano(
        objetivo="Registrar o pagamento do aluguel",
        etapas=[
            Etapa(numero=1, descricao="Consultar o plano de contas", ferramenta="consultar_plano_de_contas"),
            Etapa(numero=2, descricao="Identificar contas de débito e crédito", ferramenta="nenhuma"),
            Etapa(numero=3, descricao="Registrar o lançamento", ferramenta="registrar_lancamento"),
        ],
    )


def chamar(nome, args, id_="c1"):
    return AIMessage(content="", tool_calls=[{"name": nome, "args": args, "id": id_, "type": "tool_call"}])


def consulta():
    return chamar("consultar_plano_de_contas", {})


def registro(debito="4.1.2", credito="1.1.2", vd=2500.0, vc=2500.0):
    return chamar(
        "registrar_lancamento",
        {
            "debitos": [{"codigo_conta": debito, "valor": vd}],
            "creditos": [{"codigo_conta": credito, "valor": vc}],
            "historico": "Pagamento do aluguel de novembro/2026 por transferência bancária",
            "justificativa": "Despesa com aluguel aumenta a débito; saída do banco reduz o ativo a crédito.",
        },
    )


class LLMRoteirizado:
    def __init__(self, respostas, planos=None):
        self.respostas = list(respostas)
        self.planos = list(planos or [plano_padrao(), plano_padrao()])
        self.chamadas = 0

    def with_structured_output(self, _schema):
        return RunnableLambda(lambda _msgs: self.planos.pop(0))

    def bind_tools(self, _tools):
        def responder(_msgs):
            self.chamadas += 1
            if not self.respostas:
                return AIMessage(content="Não sei como continuar.")
            item = self.respostas.pop(0)
            if isinstance(item, Exception):
                raise item
            return item

        return RunnableLambda(responder)


def rodar(respostas, falha="nenhuma", limites=None, planos=None):
    ctx = Contexto(plano_de_contas=carregar_plano_de_contas(RAIZ / "data" / "plano_de_contas.json"), simular_falha=falha)
    llm = LLMRoteirizado(respostas, planos)
    return AccountingAgent(llm, ctx, limites or Limites()).executar(OPERACAO_A), ctx, llm


def test_caminho_feliz():
    r, ctx, _ = rodar([consulta(), AIMessage(content="D 4.1.2 / C 1.1.2"), registro()])
    assert r.sucesso and r.iteracoes == 3
    assert r.lancamento["debitos"][0] == {"codigo_conta": "4.1.2", "valor": "2500.00", "conta": "Despesa com aluguel"}
    assert r.lancamento["creditos"][0]["codigo_conta"] == "1.1.2"
    assert len(ctx.lancamentos) == 1


def test_falha_transitoria_tenta_de_novo():
    r, ctx, _ = rodar([consulta(), consulta(), AIMessage(content="ok"), registro()], falha="transitoria")
    assert r.sucesso and r.iteracoes == 4 and ctx.consultas == 2 and len(r.planos) == 1


def test_dado_invalido_e_descartado_e_reconsultado():
    r, ctx, _ = rodar([consulta(), consulta(), AIMessage(content="ok"), registro()], falha="dado_invalido")
    assert r.sucesso and ctx.consultas == 2


def test_falha_permanente_replaneja_e_encerra_sem_inventar():
    r, ctx, _ = rodar([consulta()] * 10, falha="permanente")
    assert not r.sucesso and r.lancamento is None and ctx.lancamentos == []
    assert len(r.planos) == 2            # plano inicial + 1 ajuste
    assert r.iteracoes == 4              # 2 tentativas por etapa x 2 planos
    assert "nenhum resultado foi inventado" in r.motivo


def test_lancamento_desbalanceado_e_recusado_e_corrigido():
    r, ctx, _ = rodar([consulta(), AIMessage(content="ok"), registro(vc=2000.0), registro()])
    assert r.sucesso and r.iteracoes == 4 and len(ctx.lancamentos) == 1


def test_conta_inventada_e_recusada():
    r, _, _ = rodar([consulta(), AIMessage(content="ok"), registro(debito="4.1.9"), registro()])
    assert r.sucesso and r.lancamento["debitos"][0]["codigo_conta"] == "4.1.2"


def test_limite_de_iteracoes():
    analise = [AIMessage(content="pensando")] * 20
    plano_longo = Plano(objetivo="x", etapas=[Etapa(numero=i, descricao="analisar", ferramenta="nenhuma") for i in range(1, 30)])
    r, _, llm = rodar(analise, limites=Limites(max_iteracoes=5), planos=[plano_longo])
    assert not r.sucesso and r.iteracoes == 5 and llm.chamadas == 5
    assert "Limite máximo de 5 iterações" in r.motivo


def test_erro_do_llm_nao_trava():
    r, _, _ = rodar([RuntimeError("rate limit"), consulta(), AIMessage(content="ok"), registro()])
    assert r.sucesso and r.iteracoes == 4


def test_plano_termina_sem_lancamento():
    so_analise = Plano(objetivo="x", etapas=[Etapa(numero=1, descricao="analisar", ferramenta="nenhuma")])
    r, _, _ = rodar([AIMessage(content="a"), AIMessage(content="b")], planos=[so_analise, so_analise])
    assert not r.sucesso and r.lancamento is None and len(r.planos) == 2


def test_segundo_registro_na_mesma_resposta_e_bloqueado():
    dupla = AIMessage(content="", tool_calls=[registro().tool_calls[0], {**registro().tool_calls[0], "id": "c2"}])
    r, ctx, _ = rodar([consulta(), AIMessage(content="ok"), dupla])
    assert r.sucesso and len(ctx.lancamentos) == 1
