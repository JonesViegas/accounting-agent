# AccountingAgent 0.4

Primeiro workflow agentic completo do AccountingAgent — Desafio do Ciclo 1 (Planning e Execução)
do curso **Engenharia de Agentes em Produção** (I2A2 Brasil, Série IA para Experts).

O agente recebe uma operação contábil em texto livre, **gera um plano**, **executa o plano com
ferramentas** (function calling) dentro de um **agent loop** com limites, e entrega um
**lançamento em partidas dobradas validado por código determinístico**.

## Como funciona

```
operação (texto livre)
   │
   ▼
1. PLANEJAR   LLM → plano estruturado (lista ordenada de etapas) → log
   │
   ▼
2. EXECUTAR   loop: o código percorre o plano; a cada iteração o LLM executa 1 etapa
   │            ├─ consultar_plano_de_contas   (tool)
   │            └─ registrar_lancamento        (tool, valida antes de gravar)
   │          falha? → tenta de novo → ajusta o plano → encerra com mensagem clara
   ▼
3. VALIDAR    código determinístico: débitos = créditos, contas existem, valor confere
   │
   ▼
lançamento (débito, crédito, valor, histórico, justificativa)
```

| Requisito do desafio | Onde está |
|---|---|
| Plano explícito antes de agir, no log | `accounting_agent/planejador.py` |
| Ferramentas por function calling | `accounting_agent/ferramentas.py` |
| Agent loop, encerramento, limite de iterações, falhas | `accounting_agent/agente.py` |
| Validação determinística | `accounting_agent/validacao.py` |
| Plano de contas fora do prompt (só via ferramenta) | `data/plano_de_contas.json` |
| LLM real via LangChain, chave fora do código | `accounting_agent/config.py`, `.env` |

## Como executar

Requer Python 3.10+.

```bash
python -m venv .venv
source .venv/bin/activate            # Windows: .venv\Scripts\activate
pip install -r requirements.txt

cp .env.example .env                 # Windows: copy .env.example .env
# edite o .env: defina LLM_MODEL e a chave de API do seu provedor
```

Por padrão o `.env.example` usa o Gemini (`google_genai:gemini-3.1-flash-lite`), que funciona com uma
chave gratuita do Google AI Studio em `GOOGLE_API_KEY`.

O modelo é escolhido em `LLM_MODEL`, no formato `provedor:modelo` (ex.: `openai:...`,
`anthropic:...`, `google_genai:...`, `groq:...`). Se o provedor não for OpenAI, instale o pacote
correspondente (`langchain-anthropic`, `langchain-google-genai`, `langchain-groq`...).
O modelo precisa suportar function calling.

```bash
python -m accounting_agent --operacao A          # operação obrigatória
python -m accounting_agent --operacao B          # opcionais
python -m accounting_agent --operacao C
python -m accounting_agent --texto "Pagamento de fornecedor no valor de R$ 300,00 em dinheiro."
```

Cada execução imprime o log passo a passo e o salva em `logs/execucao_<data>_<hora>.log`
(a evidência de execução; as da entrega estão em `docs/evidencias/`). Os lançamentos aceitos vão para `saida/livro_diario.json`.

### Demonstrando o tratamento de falhas

```bash
python -m accounting_agent --operacao A --simular-falha transitoria    # 1ª consulta falha → tenta de novo
python -m accounting_agent --operacao A --simular-falha dado_invalido  # 1ª consulta devolve JSON corrompido → descarta e reconsulta
python -m accounting_agent --operacao A --simular-falha permanente     # falha sempre → replaneja → encerra sem inventar resultado
```

A falha é injetada só na ferramenta de consulta; o restante da execução continua real.

## Ferramentas

| Nome | Entrada | Saída (JSON) |
|---|---|---|
| `consultar_plano_de_contas` | `grupo` (opcional: Ativo, Passivo, Receita, Despesa) | `{"status":"ok","contas":[{codigo, conta, grupo}]}` ou `{"status":"erro","erros":[...]}` |
| `registrar_lancamento` | `debitos[]` e `creditos[]` (`codigo_conta`, `valor`), `historico`, `justificativa`, `data_lancamento` (opcional) | `{"status":"ok","lancamento":{...}}` ou `{"status":"erro","erros":[...]}` (nada é gravado) |

## Agent loop

- **Uma iteração = uma chamada ao LLM** para executar a etapa atual do plano.
- **Encerra com sucesso** quando um lançamento é registrado e aprovado na validação.
- **Encerra com falha (mensagem clara, sem lançamento)** quando: atinge `MAX_ITERACOES` (padrão 10);
  uma etapa esgota `MAX_TENTATIVAS_ETAPA` (padrão 2) e não há mais replanejamento (`MAX_REPLANOS`, padrão 1);
  ou o plano termina sem lançamento.
- **Falhas tratadas:** exceção na ferramenta, JSON ilegível, plano de contas vazio/incompleto,
  lançamento recusado pela validação, ferramenta prevista não chamada, erro na chamada ao LLM.

## Testes

```bash
python -m pytest -q
```

Os testes cobrem a validação e o loop. O loop é testado com um LLM roteirizado **apenas nos
testes**, para reproduzir falhas e limites sem custo; a execução do agente usa sempre um LLM real.

## Estrutura

```
accounting_agent/
  __main__.py     CLI
  agente.py       agent loop (planejar → executar → validar)
  planejador.py   geração e ajuste do plano (saída estruturada)
  ferramentas.py  tools expostas ao LLM
  validacao.py    regras determinísticas
  config.py       configuração por variáveis de ambiente
  log.py          log em terminal e arquivo
data/plano_de_contas.json
docs/RELATORIO.md  relatório do plano (roteiro da seção 5 do desafio)
tests/
```

## Licença

MIT.
