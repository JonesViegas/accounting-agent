# Relatório do plano — Desafio do Ciclo 1 (AccountingAgent 0.4)

## 1. Identificação

- **Nome:** Jones Carlos Viegas
- **E-mail de inscrição:** [jonestga.ifmt@gmail.com]
- **Repositório:** https://github.com/JonesViegas/accounting-agent
- **Commit/tag entregue:** tag `v0.4`
- **LLM utilizado:** `google_genai:gemini-3.1-flash-lite` (Google AI Studio), via LangChain `init_chat_model`, temperatura 0

## 2. Operação resolvida

| Operação | Texto de entrada | Resultado esperado |
|---|---|---|
| **A (obrigatória)** | Pagamento do aluguel do escritório referente a novembro de 2026, no valor de R$ 2.500,00, por transferência bancária. | D 4.1.2 Despesa com aluguel — C 1.1.2 Bancos conta movimento — R$ 2.500,00 |
| B (opcional) | Compra de material de escritório à vista, no valor de R$ 480,00, paga em dinheiro. | D 4.1.1 Despesa com material de escritório — C 1.1.1 Caixa — R$ 480,00 |
| C (opcional) | Recebimento de R$ 1.200,00 de um cliente, referente a uma duplicata, depositado na conta bancária. | D 1.1.2 Bancos conta movimento — C 1.1.3 Clientes (duplicatas a receber) — R$ 1.200,00 |

As três foram resolvidas e o lançamento obtido **confere** com o esperado em todas (ver seção 6).

## 3. O plano do agente

**Como é gerado.** Antes de qualquer ação, o LLM é chamado com saída estruturada
(`with_structured_output`) e devolve um objeto `Plano`: um objetivo e uma lista ordenada de etapas,
cada uma com número, descrição e a ferramenta que usa (`consultar_plano_de_contas`,
`registrar_lancamento` ou `nenhuma`). O plano é gravado no log e só então a execução começa.
O planejador conhece as ferramentas, mas não o plano de contas.

**Etapas planejadas na operação A** (copiadas do log da execução real, `docs/evidencias/01_operacao_A.log`):

1. Consultar o plano de contas para identificar as contas de despesa de aluguel e a conta bancária utilizada. [`consultar_plano_de_contas`]
2. Analisar a natureza da operação para definir o débito na conta de despesa e o crédito na conta de ativo (banco). [nenhuma]
3. Registrar o lançamento contábil do pagamento do aluguel com o valor de R$ 2.500,00. [`registrar_lancamento`]

O plano é gerado pelo LLM a cada execução, então o texto das etapas varia; a estrutura (consultar → analisar → registrar) se manteve em todas as execuções. Em algumas, o LLM incluiu uma etapa extra de análise (ex.: conferir a igualdade de débitos e créditos), o que é aceito pelo loop.

**Motivo da ordem.** O agente não conhece as contas; precisa consultá-las antes de classificar a
operação, e só pode registrar depois de decidir débito e crédito. O registro vem por último porque
é a única etapa com efeito (grava no livro diário).

**Se uma etapa falha.** Três níveis, nesta ordem:

1. **Tenta de novo** a mesma etapa, com o erro da ferramenta no contexto (até `MAX_TENTATIVAS_ETAPA` = 2).
2. **Ajusta o plano**: o LLM recebe o plano anterior e a descrição da falha e gera um novo plano
   para o que falta (até `MAX_REPLANOS` = 1). O plano ajustado também vai para o log.
3. **Encerra com mensagem clara**, sem lançamento, dizendo qual etapa falhou e por quê.

## 4. Execução

**Ferramentas**

| Nome | Entrada | Saída |
|---|---|---|
| `consultar_plano_de_contas` | `grupo` (opcional) | JSON `{"status":"ok","contas":[{codigo, conta, grupo}]}` ou `{"status":"erro","erros":[...]}` |
| `registrar_lancamento` | `debitos[]`, `creditos[]` (cada partida: `codigo_conta`, `valor`), `historico`, `justificativa`, `data_lancamento` (opcional) | JSON `{"status":"ok","lancamento":{...}}`; se a validação reprovar, `{"status":"erro","erros":[...]}` e nada é gravado |

As duas são chamadas pelo LLM por function calling (`bind_tools` do LangChain). O plano de contas
fica em `data/plano_de_contas.json` e só chega ao LLM pelo retorno da ferramenta.

**Funcionamento do loop.** O código percorre o plano etapa por etapa. Cada iteração é uma chamada
ao LLM pedindo a execução da etapa atual. Se o LLM pede ferramentas, o código as executa, confere
o retorno (JSON legível, formato esperado, `status`) e devolve o resultado ao LLM. Etapa concluída
avança o índice do plano; etapa com falha entra no tratamento descrito na seção 3.

**Critério de encerramento.** Sucesso: existe um lançamento registrado e aprovado na validação.
Falha: limite de iterações atingido; etapa sem tentativas e sem replanejamento disponível; ou plano
concluído sem lançamento.

**Limite de iterações.** `MAX_ITERACOES` = 10 chamadas ao LLM no loop de execução (configurável no `.env`).

## 5. Resultado

**Lançamento gerado (operação A):**

```
LANÇAMENTO Nº 1 - data 2026-11-30
  D - 4.1.2 Despesa com aluguel        R$ 2500.00
  C - 1.1.2 Bancos conta movimento     R$ 2500.00
  Histórico: Pagamento do aluguel do escritório referente a novembro de 2026.
  Justificativa: Reconhecimento de despesa com aluguel (débito) e saída de recursos da conta bancária (crédito).
Total débitos = 2500.00 | Total créditos = 2500.00 | contas existem no plano: sim
Conferência com o resultado esperado da operação A: CONFERE
```

**Operações opcionais:**

| Operação | Débito | Crédito | Valor | Histórico | Conferência |
|---|---|---|---|---|---|
| B | 4.1.1 Despesa com material de escritório | 1.1.1 Caixa | R$ 480,00 | Compra de material de escritório à vista em dinheiro. | CONFERE |
| C | 1.1.2 Bancos conta movimento | 1.1.3 Clientes (duplicatas a receber) | R$ 1.200,00 | Recebimento de duplicata de cliente depositado em conta bancária. | CONFERE |

**Como foi validado.** Por código determinístico (`accounting_agent/validacao.py`), sem LLM, em dois
momentos: dentro de `registrar_lancamento`, antes de gravar, e de novo ao final do loop. Regras:
há débito e crédito; toda conta existe no plano de contas; valores positivos; total de débitos igual
ao de créditos (aritmética em `Decimal`); a mesma conta não aparece dos dois lados; histórico e
justificativa preenchidos; e o total confere com o valor extraído do texto da operação por regex.
Para as operações A, B e C a CLI ainda compara o lançamento com o resultado esperado e registra
`CONFERE` ou `DIVERGE` no log.

## 6. Evidências de execução

Todas as execuções abaixo foram feitas com o LLM real (Gemini via LangChain) em 30/11/2026.
Os logs completos estão em [`docs/evidencias/`](evidencias/):

| Arquivo | Comando | Resultado |
|---|---|---|
| `01_operacao_A.log` | `--operacao A` | SUCESSO em 3 iterações, CONFERE |
| `02_operacao_B.log` | `--operacao B` | SUCESSO em 3 iterações, CONFERE |
| `03_operacao_C.log` | `--operacao C` | SUCESSO em 3 iterações, CONFERE |
| `04_falha_transitoria.log` | `--operacao A --simular-falha transitoria` | 1ª consulta falha → **nova tentativa** → SUCESSO em 4 iterações |
| `05_falha_dado_invalido.log` | `--operacao A --simular-falha dado_invalido` | erro 429 real do provedor + JSON corrompido → **replanejamento** → SUCESSO em 5 iterações |
| `06_falha_permanente.log` | `--operacao A --simular-falha permanente` | 2 falhas → **replanejamento** → 2 falhas → **encerra sem lançamento**, com mensagem clara |

**Log completo da operação A:**

```
2026-11-30 00:23:29 | LLM: gemini-3.1-flash-lite | falha simulada: nenhuma
2026-11-30 00:23:29 | ==============================================================================
2026-11-30 00:23:29 | ACCOUNTINGAGENT 0.4 - INÍCIO
2026-11-30 00:23:29 | OPERAÇÃO: Pagamento do aluguel do escritório referente a novembro de 2026, no valor de R$ 2.500,00, por transferência bancária.
2026-11-30 00:23:29 | Valor extraído do texto por código (regex): 2500.00
2026-11-30 00:23:29 | Limites: max_iteracoes=10, max_tentativas_etapa=2, max_replanos=1
2026-11-30 00:23:29 | ------------------------------------------------------------------------------
2026-11-30 00:23:29 | FASE 1 - PLANEJAMENTO
2026-11-30 00:23:30 | PLANO GERADO - objetivo: Registrar o pagamento do aluguel do escritório referente a novembro de 2026 via transferência bancária.
2026-11-30 00:23:30 |   etapa 1: Consultar o plano de contas para identificar as contas de despesa de aluguel e a conta bancária utilizada. [ferramenta: consultar_plano_de_contas]
2026-11-30 00:23:30 |   etapa 2: Analisar a natureza da operação para definir o débito na conta de despesa e o crédito na conta de ativo (banco). [ferramenta: nenhuma]
2026-11-30 00:23:30 |   etapa 3: Registrar o lançamento contábil do pagamento do aluguel com o valor de R$ 2.500,00. [ferramenta: registrar_lancamento]
2026-11-30 00:23:30 | ------------------------------------------------------------------------------
2026-11-30 00:23:30 | FASE 2 - EXECUÇÃO (agent loop)
2026-11-30 00:23:30 | ITERAÇÃO 1/10 - etapa 1/3: Consultar o plano de contas para identificar as contas de despesa de aluguel e a conta bancária utilizada. [ferramenta: consultar_plano_de_contas]
2026-11-30 00:23:32 |   FERRAMENTA -> consultar_plano_de_contas({})
2026-11-30 00:23:32 |   RESULTADO <- [ok] {"status": "ok", "contas": [{"codigo": "1.1.1", "conta": "Caixa", "grupo": "Ativo"}, {"codigo": "1.1.2", "conta": "Bancos conta movimento", "grupo": "Ativo"}, {"codigo": "1.1.3", "conta": "Clientes (duplicatas a receber)", "grupo": "Ativo"}, {"codigo": "2.1.1", "conta": "Fornecedores", "grupo": "Passivo"}, {"codigo": "3.1.1", "conta": "Receita de serviços", "grupo": "Receita"}, {"codigo": "4.1.1", "conta": "Despesa com material de escritório", "grupo": "Despesa"}, {"codigo": "4.1.2", "conta": "Despesa com aluguel", "grupo": "Despesa"}]}
2026-11-30 00:23:32 | ITERAÇÃO 2/10 - etapa 2/3: Analisar a natureza da operação para definir o débito na conta de despesa e o crédito na conta de ativo (banco). [ferramenta: nenhuma]
2026-11-30 00:23:33 |   LLM: A operação consiste no pagamento de uma despesa, o que aumenta o saldo da conta de despesa e diminui o saldo da conta de ativo (banco).

- **Débito:** Conta de despesa (4.1.2 - Despesa com aluguel), pois despesas aumentam a débito.
- **Crédito:** Conta de ativo (1.1.2 - Bancos conta movimento), pois o ativo diminui a crédito.
2026-11-30 00:23:33 | ITERAÇÃO 3/10 - etapa 3/3: Registrar o lançamento contábil do pagamento do aluguel com o valor de R$ 2.500,00. [ferramenta: registrar_lancamento]
2026-11-30 00:23:34 |   FERRAMENTA -> registrar_lancamento({"justificativa": "Reconhecimento de despesa com aluguel (débito) e saída de recursos da conta bancária (crédito).", "historico": "Pagamento do aluguel do escritório referente a novembro de 2026.", "debitos": [{"codigo_conta": "4.1.2", "valor": 2500}], "creditos": [{"codigo_conta": "1.1.2", "valor": 2500}]})
2026-11-30 00:23:34 |   RESULTADO <- [ok] {"status": "ok", "lancamento": {"data": "2026-11-30", "debitos": [{"codigo_conta": "4.1.2", "valor": "2500.00", "conta": "Despesa com aluguel"}], "creditos": [{"codigo_conta": "1.1.2", "valor": "2500.00", "conta": "Bancos conta movimento"}], "historico": "Pagamento do aluguel do escritório referente a novembro de 2026.", "justificativa": "Reconhecimento de despesa com aluguel (débito) e saída de recursos da conta bancária (crédito).", "id": 1, "registrado_em": "2026-11-30T00:23:34"}}
2026-11-30 00:23:34 | ------------------------------------------------------------------------------
2026-11-30 00:23:34 | FASE 3 - VALIDAÇÃO DETERMINÍSTICA FINAL
2026-11-30 00:23:34 |   Total débitos = 2500.00 | Total créditos = 2500.00 | contas existem no plano: sim
2026-11-30 00:23:34 | ------------------------------------------------------------------------------
2026-11-30 00:23:34 | ENCERRAMENTO: SUCESSO após 3 iteração(ões) - Lançamento registrado e validado (débitos = créditos; contas existentes).
2026-11-30 00:23:34 | LANÇAMENTO Nº 1 - data 2026-11-30
2026-11-30 00:23:34 |   D - 4.1.2 Despesa com aluguel  R$ 2500.00
2026-11-30 00:23:34 |   C - 1.1.2 Bancos conta movimento  R$ 2500.00
2026-11-30 00:23:34 |   Histórico: Pagamento do aluguel do escritório referente a novembro de 2026.
2026-11-30 00:23:34 |   Justificativa: Reconhecimento de despesa com aluguel (débito) e saída de recursos da conta bancária (crédito).
2026-11-30 00:23:34 | ==============================================================================
2026-11-30 00:23:34 | Conferência com o resultado esperado da operação A: CONFERE
2026-11-30 00:23:34 | Log desta execução salvo em: D:\Projetos\Curs0_i2a2\accounting-agent-0.4\accounting-agent\logs\execucao_20261130_002328.log
```

**Trecho do encerramento com falha permanente** (`06_falha_permanente.log`):

```
REPLANEJAMENTO 1/1 - motivo: a etapa 1 (...) falhou 2 vez(es). ...
ENCERRAMENTO: FALHA após 4 iteração(ões) - Execução encerrada sem lançamento: a etapa 1 (...) falhou 2 vez(es).
Última falha: consultar_plano_de_contas: {"status": "erro", "erros": ["A ferramenta falhou: ConnectionError:
[falha simulada] serviço do plano de contas indisponível"]}. Limite de replanejamento atingido; nenhum resultado foi inventado.
```

## 7. O que resolvi e o que não resolvi

**Funciona** (confirmado nas execuções da seção 6)

- Plano explícito e estruturado, gerado antes da execução e registrado no log.
- Duas ferramentas chamadas por function calling, com entradas e saídas em JSON.
- Agent loop com critério de encerramento, limite de iterações, nova tentativa, replanejamento e encerramento claro.
- Lançamento em partidas dobradas validado por código determinístico.
- Chave de API fora do código (`.env` no `.gitignore`), README com instruções, licença MIT.
- Falhas reais do provedor (429 de cota, 503/504 de sobrecarga) também são tratadas pelo mesmo mecanismo:
  o agente tenta de novo ou encerra com mensagem clara, sem travar (timeout de 60 s por chamada ao LLM).
- 18 testes automatizados passando (`python -m pytest -q`).

**Limitações**

- Só operações simples, com um valor único; com mais de um valor no texto a conferência de valor é dispensada.
- Um lançamento por execução.
- A validação garante que o lançamento é *consistente* (débitos = créditos, contas existentes, valor correto),
  não que a classificação contábil é a *correta*: escolher débito e crédito continua a cargo do LLM.
  A conferência com o esperado só existe para as três operações do desafio.
- O plano de contas é o simplificado do desafio; operações sem conta adequada terminam em falha.
- O livro diário é um arquivo JSON local, sem controle de concorrência.
- A falha de ferramenta é simulada por parâmetro; não há integração externa real que falhe sozinha.
- Dependência do plano gratuito do Google AI Studio: modelos mais novos (`gemini-3.7/3.8-flash`) estavam
  sobrecarregados (504) e a cota diária gratuita do `gemini-3.5-flash` se esgotou durante os testes (429).
  Por isso a versão entregue usa `gemini-3.1-flash-lite`, que é rápido e suficiente para a tarefa.
- O replanejamento consome a mesma cota do LLM; se a falha for do próprio provedor, replanejar não resolve.

**O que eu faria diferente**

- Distinguir falha do provedor de LLM (cota, sobrecarga) de falha da ferramenta: na primeira, esperar o
  `retryDelay` informado ou trocar para um modelo de reserva, em vez de gastar o replanejamento.
- Permitir vários lançamentos por operação e operações com mais de um valor.
- Replanejamento parcial (só a etapa que falhou) em vez de um plano novo.
- Testes de regressão com um conjunto maior de operações reais, rodando contra o LLM periodicamente.
