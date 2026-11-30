# Relatório do plano — Desafio do Ciclo 1 (AccountingAgent 0.4)

> Itens marcados com **[PREENCHER]** dependem de você ou da sua execução real.

## 1. Identificação

- **Nome:** [PREENCHER]
- **E-mail de inscrição:** [PREENCHER]
- **Repositório:** [PREENCHER — link do GitHub]
- **Commit/tag entregue:** `v0.4` ([PREENCHER — hash do commit])
- **LLM utilizado:** [PREENCHER — valor de LLM_MODEL]

## 2. Operação resolvida

| Operação | Texto de entrada | Resultado esperado |
|---|---|---|
| **A (obrigatória)** | Pagamento do aluguel do escritório referente a novembro de 2026, no valor de R$ 2.500,00, por transferência bancária. | D 4.1.2 Despesa com aluguel — C 1.1.2 Bancos conta movimento — R$ 2.500,00 |
| B (opcional) | Compra de material de escritório à vista, no valor de R$ 480,00, paga em dinheiro. | D 4.1.1 Despesa com material de escritório — C 1.1.1 Caixa — R$ 480,00 |
| C (opcional) | Recebimento de R$ 1.200,00 de um cliente, referente a uma duplicata, depositado na conta bancária. | D 1.1.2 Bancos conta movimento — C 1.1.3 Clientes (duplicatas a receber) — R$ 1.200,00 |

[PREENCHER — mantenha na tabela só as operações que você de fato executou.]

## 3. O plano do agente

**Como é gerado.** Antes de qualquer ação, o LLM é chamado com saída estruturada
(`with_structured_output`) e devolve um objeto `Plano`: um objetivo e uma lista ordenada de etapas,
cada uma com número, descrição e a ferramenta que usa (`consultar_plano_de_contas`,
`registrar_lancamento` ou `nenhuma`). O plano é gravado no log e só então a execução começa.
O planejador conhece as ferramentas, mas não o plano de contas.

**Etapas planejadas na operação A:** [PREENCHER — copie do log da sua execução. O plano típico é:]

1. Consultar o plano de contas (`consultar_plano_de_contas`).
2. Analisar a operação e escolher as contas de débito e de crédito (sem ferramenta).
3. Registrar o lançamento em partidas dobradas (`registrar_lancamento`).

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

**Lançamento gerado (operação A):** [PREENCHER — copie do final do log]

```
D - 4.1.2 Despesa com aluguel            R$ 2500.00
C - 1.1.2 Bancos conta movimento         R$ 2500.00
Histórico: ...
Justificativa: ...
```

**Como foi validado.** Por código determinístico (`accounting_agent/validacao.py`), sem LLM, em dois
momentos: dentro de `registrar_lancamento`, antes de gravar, e de novo ao final do loop. Regras:
há débito e crédito; toda conta existe no plano de contas; valores positivos; total de débitos igual
ao de créditos (aritmética em `Decimal`); a mesma conta não aparece dos dois lados; histórico e
justificativa preenchidos; e o total confere com o valor extraído do texto da operação por regex.
Para as operações A, B e C a CLI ainda compara o lançamento com o resultado esperado e registra
`CONFERE` ou `DIVERGE` no log.

## 6. Evidências de execução

[PREENCHER — cole aqui o conteúdo de `logs/execucao_*.log` de uma execução completa da operação A
(`python -m accounting_agent --operacao A`). Sugestão: anexe também uma execução com
`--simular-falha transitoria` e uma com `--simular-falha permanente`, para comprovar o tratamento de falhas.]

```
(log da execução)
```

## 7. O que resolvi e o que não resolvi

**Funciona** [PREENCHER — confirme cada item com a sua execução]

- Plano explícito e estruturado, gerado antes da execução e registrado no log.
- Duas ferramentas chamadas por function calling, com entradas e saídas em JSON.
- Agent loop com critério de encerramento, limite de iterações, nova tentativa, replanejamento e encerramento claro.
- Lançamento em partidas dobradas validado por código determinístico.
- Chave de API fora do código (`.env` no `.gitignore`), README com instruções, licença MIT.

**Limitações**

- Só operações simples, com um valor único; com mais de um valor no texto a conferência de valor é dispensada.
- Um lançamento por execução.
- A validação garante que o lançamento é *consistente* (débitos = créditos, contas existentes, valor correto),
  não que a classificação contábil é a *correta*: escolher débito e crédito continua a cargo do LLM.
  A conferência com o esperado só existe para as três operações do desafio.
- O plano de contas é o simplificado do desafio; operações sem conta adequada terminam em falha.
- O livro diário é um arquivo JSON local, sem controle de concorrência.
- A falha de ferramenta é simulada por parâmetro; não há integração externa real que falhe sozinha.

**O que eu faria diferente** [PREENCHER — suas conclusões. Ideias: permitir vários lançamentos por
operação; replanejamento parcial em vez de plano novo; testes de regressão com um conjunto maior de operações.]
