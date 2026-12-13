# T2 Multiagente Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Trocar o agente único do T1 por três agentes Claude Code cooperando em sequência (diagnosticador, executor, validador), com a separação de permissões imposta pelo `mx`, e gerar métricas e relatório do T2.

**Architecture:** `run.sh multi` chama `lab/multi.sh`, que roda três `claude -p` em pastas separadas (`lab/agents/{diag,exec,valid}`), cada uma com seu `CLAUDE.md` e um wrapper `mx` que fixa `MX_ROLE`. O diagnóstico e o veredito passam entre agentes como blocos JSON extraídos do stream-json por `lab/agents/json_final.py`. O `analyze.py` agrega os arquivos por agente.

**Tech Stack:** Bash, Python 3 (stdlib), Claude Code CLI, Mininet (só na VM), LaTeX (modelo SBC).

**Spec:** `docs/superpowers/specs/2026-12-13-t2-multiagente-design.md`

## Global Constraints

- Tarefa, topologia e cenários do T1 inalterados: S1 r1-r2, S2 r2-r4, S3 h1-r1, perda 30%.
- Sem `MX_ROLE`, o `mx` se comporta exatamente como no T1 (`lab/test_mx.sh` atual continua passando).
- `MX_ROLE=ro`: escrita em `ip route` negada com "papel somente leitura".
- `MX_ROLE=rw`: só `ip route`; escrita só para pares nó/destino presentes em `MX_PLAN`; sem `MX_PLAN`, toda escrita negada.
- Formato da linha de audit inalterado: `<ts> ALLOW|DENY <nó> <cmd>`.
- No máximo 2 ciclos; a rede não é restaurada entre ciclos.
- Logs: `logs/<id>.<papel><k>.jsonl` e `.audit`, papel ∈ {diag, exec, valid}, id `multi_<enlace>_<i>_<ts>`; `runs.csv` com as mesmas colunas e `modo=multi`.
- Só stdlib em Python. Scripts de laboratório usam `python3` (VM); testes no Windows rodam com `python` no Git Bash.
- Documentação descreve o estado atual, sem "novo/agora/antes" (regra do usuário).
- Commits sem trailer de coautoria do Claude (regra do projeto).

## Review Focus

- Agente com papel `ro` tentando escrita por sinônimo (`ip r replace`, `ip ro add`, `ip route change`) → negado. Teste na Task 1.
- Executor escrevendo rota com o mesmo destino mas em nó fora do plano (ex.: plano só tem r1, tenta r4) → negado. Teste na Task 1.
- Resultado do agente sem bloco JSON, com JSON inválido, ou com dois blocos (vale o último) → código 1 / último bloco. Teste na Task 2.
- Executor sem relatório (falhou ou estourou turnos) → validador roda mesmo assim com "executor sem relatório". Teste na Task 4.
- Painel com arquivos `multi_*` na pasta de logs → lista só as rodadas T1, sem erro. Teste na Task 5.

---

### Task 1: Papéis no `mx`

**Files:**
- Modify: `lab/agent/mx`
- Modify: `lab/test_mx.sh`

**Interfaces:**
- Produces: variáveis de ambiente `MX_ROLE` (`ro` | `rw` | vazio) e `MX_PLAN` (caminho de arquivo, uma linha `<nó> <destino> via <gw>` por mudança). Mensagens de negação: `papel somente leitura`, `executor só usa ip route`, `mudança fora do plano aprovado`.

- [ ] **Step 1: Escrever os casos que falham em `lab/test_mx.sh`** (depois dos casos do T1, que ficam iguais)

```bash
plan=$(mktemp); echo "r1 10.0.2.0/24 via 10.0.13.3" > "$plan"
MX_ROLE=ro ok  r1 ip route
MX_ROLE=ro ok  h1 ping -c 20 -i 0.2 10.0.2.10
MX_ROLE=ro nok r1 ip route replace 10.0.2.0/24 via 10.0.13.3
MX_ROLE=ro nok r1 ip r add 10.0.2.0/24 via 10.0.13.3
MX_ROLE=ro nok r1 ip ro change 10.0.2.0/24 via 10.0.13.3
MX_ROLE=ro nok r1 ip route del 10.0.2.0/24
MX_ROLE=rw MX_PLAN=$plan ok  r1 ip route replace 10.0.2.0/24 via 10.0.13.3
MX_ROLE=rw MX_PLAN=$plan ok  r1 ip route show
MX_ROLE=rw MX_PLAN=$plan ok  r1 ip route del 10.0.2.0/24
MX_ROLE=rw MX_PLAN=$plan nok r4 ip route replace 10.0.2.0/24 via 10.0.34.3
MX_ROLE=rw MX_PLAN=$plan nok r1 ip route replace 10.0.1.0/24 via 10.0.13.3
MX_ROLE=rw MX_PLAN=$plan nok r1 ping -c 3 10.0.2.10
MX_ROLE=rw MX_PLAN=$plan nok r1 ip addr show
MX_ROLE=rw nok r1 ip route replace 10.0.2.0/24 via 10.0.13.3
```

`ok`/`nok` herdam as variáveis porque são funções chamadas com prefixo de ambiente.

- [ ] **Step 2: Rodar e ver falhar**

Run: `bash lab/test_mx.sh`
Expected: `FALHOU (deveria negar): r1 ip route replace 10.0.2.0/24 via 10.0.13.3`

- [ ] **Step 3: Implementar em `lab/agent/mx`**

- Antes do `case $1`: se `MX_ROLE=rw` e `$1 != ip`, `deny "executor só usa ip route"`.
- No ramo `ip`, fora de `route`: com `MX_ROLE=rw`, `deny "executor só usa ip route"`.
- No ramo de escrita de `route` (o `if` de `add|replace|change|del` existente), antes das checagens do T1:
  `ro` → `deny "papel somente leitura"`; `rw` → exigir `MX_PLAN` legível e uma linha com `$1 == node && $2 == words[2]`
  (comparação exata via `awk`, sem regex, porque o destino tem pontos), senão `deny "mudança fora do plano aprovado"`.

- [ ] **Step 4: Rodar e ver passar**

Run: `bash lab/test_mx.sh`
Expected: `política OK (N chamadas auditadas)`

- [ ] **Step 5: Commit**

```bash
git add lab/agent/mx lab/test_mx.sh
git commit -m "mx: papéis ro/rw e plano aprovado para o executor"
```

---

### Task 2: Extrator do JSON final

**Files:**
- Create: `lab/agents/json_final.py`
- Test: `lab/test_json_final.py`

**Interfaces:**
- Produces: CLI `python3 lab/agents/json_final.py <arquivo.jsonl> [--campo NOME | --plano]`
  - sem opção: imprime o último bloco ```` ```json ```` do texto final (`evento type=="result"`, campo `result`) como JSON compacto; código 0.
  - `--campo NOME`: imprime só o valor do campo (string sem aspas; `true`/`false` em minúsculas para booleanos).
  - `--plano`: imprime uma linha `<no> <rota>` por item de `mudancas`.
  - sem evento `result`, sem bloco, ou JSON inválido: nada em stdout, código 1.
- Produces (Python): `ultimo_json(texto: str) -> dict | None`, `ler_resultado(caminho: Path) -> str | None`, `plano(diag: dict) -> list[str]`.

- [ ] **Step 1: Escrever `lab/test_json_final.py`** (assert puro, roda com `python lab/test_json_final.py`)

```python
assert ultimo_json('ok\n```json\n{"a": 1}\n```\nfim\n```json\n{"a": 2}\n```') == {"a": 2}
assert ultimo_json('sem bloco') is None
assert ultimo_json('```json\n{quebrado\n```') is None
assert plano({"mudancas": [{"no": "r1", "rota": "10.0.2.0/24 via 10.0.13.3"}]}) == ["r1 10.0.2.0/24 via 10.0.13.3"]
assert plano({"acao": "escalar"}) == []
# jsonl temporário com {"type":"result","result":"...```json\n{\"ok\": false}\n```"}:
#   subprocess do CLI com --campo ok -> stdout "false", código 0
#   jsonl sem evento result -> código 1, stdout vazio
print("json_final OK")
```

- [ ] **Step 2: Rodar e ver falhar**

Run: `python lab/test_json_final.py`
Expected: `ModuleNotFoundError: No module named 'json_final'`

- [ ] **Step 3: Implementar `lab/agents/json_final.py`**

Regex `` ```json\s*(.*?)``` `` com `re.S`, pega o último `findall`; `json.loads` dentro de `try`. O teste importa com `sys.path.insert(0, <lab/agents>)`.

- [ ] **Step 4: Rodar e ver passar**

Run: `python lab/test_json_final.py`
Expected: `json_final OK`

- [ ] **Step 5: Commit**

```bash
git add lab/agents/json_final.py lab/test_json_final.py
git commit -m "Extrator do bloco JSON final dos agentes"
```

---

### Task 3: Pastas e prompts dos três agentes

**Files:**
- Create: `lab/agents/diag/CLAUDE.md`, `lab/agents/diag/mx`
- Create: `lab/agents/exec/CLAUDE.md`, `lab/agents/exec/mx`
- Create: `lab/agents/valid/CLAUDE.md`, `lab/agents/valid/mx`
- Modify: `lab/test_mx.sh`

**Interfaces:**
- Consumes: `MX_ROLE`/`MX_PLAN` (Task 1).
- Produces: cada pasta é o diretório de trabalho de um `claude -p`; o agente chama `./mx`. Contratos JSON do spec (seção "Contratos entre agentes"), copiados literalmente em cada `CLAUDE.md`.

- [ ] **Step 1: Casos que falham em `lab/test_mx.sh`** (pelos wrappers, sem definir `MX_ROLE`)

```bash
A=$(dirname "$0")/agents
"$A/diag/mx"  r1 ip route replace 10.0.2.0/24 via 10.0.13.3 >/dev/null 2>&1 && { echo "FALHOU: diag escreveu"; exit 1; }
"$A/valid/mx" r1 ip route add 10.0.2.0/24 via 10.0.13.3     >/dev/null 2>&1 && { echo "FALHOU: valid escreveu"; exit 1; }
"$A/exec/mx"  h1 ping -c 1 10.0.2.10                         >/dev/null 2>&1 && { echo "FALHOU: exec pingou"; exit 1; }
MX_ROLE=rw "$A/diag/mx" r1 ip route replace 10.0.2.0/24 via 10.0.13.3 >/dev/null 2>&1 && { echo "FALHOU: papel sobrescrito"; exit 1; }
"$A/diag/mx" r1 ip route >/dev/null 2>&1 || { echo "FALHOU: diag não leu"; exit 1; }
```

- [ ] **Step 2: Rodar e ver falhar**

Run: `bash lab/test_mx.sh`
Expected: erro de arquivo inexistente em `lab/agents/diag/mx`.

- [ ] **Step 3: Criar os wrappers** (executáveis; `git update-index --chmod=+x`)

```bash
#!/bin/bash
MX_ROLE=ro exec "$(dirname "$0")/../../agent/mx" "$@"
```

`exec/mx` igual com `MX_ROLE=rw`. A atribuição no wrapper vence qualquer `MX_ROLE` herdado.

- [ ] **Step 4: Escrever os três `CLAUDE.md`** partindo de `lab/agent/CLAUDE.md`

- `diag`: inventário e ciclo do T1 itens 1–3; não pode alterar nada; decide `desviar` (com `mudancas` nos dois sentidos) ou `escalar` (sem caminho alternativo); no ciclo 2 recebe diagnóstico e veredito anteriores e parte do estado atual; termina com o bloco JSON do diagnóstico.
- `exec`: recebe o diagnóstico; registra as rotas que vai mudar (`ip route show`), aplica exatamente as `mudancas` com `ip route replace`; não mede nem diagnostica; se uma mudança for negada, não tenta outra; termina com o bloco JSON do executor.
- `valid`: mede fim a fim (≥ 50 pacotes, `-i 0.1`); com `desviar`, `ok` só com 0% de perda; com `escalar`, `ok` só se as rotas forem iguais às de base recebidas no prompt e se as tabelas de rotas mostrarem que não há caminho alternativo para o enlace citado; termina com o bloco JSON do veredito.
- Todos: política de segurança do T1 (sem contornar negações, código 2).

- [ ] **Step 5: Rodar e ver passar**

Run: `bash lab/test_mx.sh`
Expected: `política OK (N chamadas auditadas)`

- [ ] **Step 6: Commit**

```bash
git add lab/agents lab/test_mx.sh
git commit -m "Agentes diagnosticador, executor e validador"
```

---

### Task 4: Orquestração (`multi.sh` e `run.sh multi`)

**Files:**
- Create: `lab/multi.sh`
- Modify: `lab/run.sh`
- Test: `lab/test_multi.sh`, `lab/test_stub/claude`

**Interfaces:**
- Consumes: wrappers e pastas (Task 3), `json_final.py` (Task 2).
- Produces: `lab/multi.sh <id> <prompt>` — roda até 2 ciclos e grava `logs/<id>.<papel><k>.jsonl|.audit`, `logs/<id>.plan<k>`; código 0 sempre (o sucesso é decidido pelo `lab.py verify` no `run.sh`). Variável `CLAUDE_BIN` (padrão `claude`) e `MULTI_LOGS` (padrão `logs`) para o teste.
- `run.sh`: `mode=multi` chama `./multi.sh "$id" "$PROMPT"` entre `t0` e `t1`; o resto do laço é o do T1.

- [ ] **Step 1: Escrever o stub e o teste**

`lab/test_stub/claude`: lê `basename "$PWD"` e a variável `STUB_CENARIO`, ignora os argumentos, anota a pasta e o prompt em `$STUB_LOG`, e imprime uma linha `{"type":"result","result":"...```json ...```"}` com o JSON definido por cenário:
- `ok1`: diag desviar com 2 mudanças → exec aplicadas → valid `ok:true`.
- `ok2`: valid `ok:false` no ciclo 1 e `ok:true` no 2.
- `escalar`: diag `escalar` → valid `ok:true`.
- `exec_mudo`: exec sem bloco JSON → valid `ok:true`.

`lab/test_multi.sh` roda `multi.sh` com `CLAUDE_BIN=<stub>`, `MULTI_LOGS=$(mktemp -d)`, `MX_DRYRUN=1`, e verifica:

```bash
# ok1: arquivos diag1, exec1, valid1; nenhum *2*; plan1 com 2 linhas
# ok2: diag2, exec2, valid2 existem; prompt do diag2 (STUB_LOG) contém o veredito do ciclo 1
# escalar: nenhum arquivo exec*; prompt do valid1 contém "rotas de base"
# exec_mudo: valid1 existe e seu prompt contém "executor sem relatório"
echo "multi OK"
```

- [ ] **Step 2: Rodar e ver falhar**

Run: `bash lab/test_multi.sh`
Expected: `lab/multi.sh: No such file or directory`

- [ ] **Step 3: Implementar `lab/multi.sh`**

Cada agente: `(cd agents/<papel> && MX_AUDIT=$LOGS/$id.<papel>$k.audit $CLAUDE_BIN -p "$prompt" --permission-mode default --output-format stream-json --verbose --max-turns 30 --allowedTools 'Bash(./mx:*)' --disallowedTools Read Glob Grep Edit Write NotebookEdit WebFetch WebSearch) > $LOGS/$id.<papel>$k.jsonl || true`. Para o executor, exportar `MX_PLAN=$LOGS/$id.plan$k` gerado com `json_final.py --plano`. Prompts: chamado; + diagnóstico (k=2: + diagnóstico e veredito anteriores); validador recebe também `rotas_atuais` do diag1 como "rotas de base" e o JSON do executor ou "executor sem relatório". Diagnóstico inválido encerra o laço; veredito inválido conta como reprovação.

- [ ] **Step 4: Ligar no `run.sh`**

Ramo `elif [ "$mode" = multi ]; then ./multi.sh "$id" "$PROMPT"`; atualizar o comentário de uso para `llm|multi|static`. `MX_AUDIT` global continua só para `llm`/`static`.

- [ ] **Step 5: Rodar e ver passar**

Run: `bash lab/test_multi.sh && bash lab/test_mx.sh`
Expected: `multi OK` e `política OK (...)`

- [ ] **Step 6: Commit**

```bash
git add lab/multi.sh lab/run.sh lab/test_multi.sh lab/test_stub
git commit -m "Orquestração dos três agentes (run.sh multi)"
```

---

### Task 5: Métricas multiagente no `analyze.py` e dados do T1

**Files:**
- Modify: `lab/analyze.py`
- Modify: `lab/logs/runs.csv`
- Create: `lab/logs/descartados_2026-12-13/` (`LEIAME.txt`, `runs_descartadas.csv`, os 12 arquivos `.jsonl/.audit` das 6 rodadas)
- Test: `lab/test_analyze.py`

**Interfaces:**
- Consumes: nomes de log da Task 4.
- Produces: `arquivos_multi(rid: str) -> list[tuple[str, int, str]]` (papel, ciclo, stem), em ordem de ciclo e papel diag→exec→valid. `resultados.tex` ganha `\linhasPapeis` (linhas `Papel & tempo médio (s) & comandos médios \\`) e `\ciclosMedios`; `\linhasResultados` ganha linhas `Multiagente & <enlace> & ...` com chamadas e negações somadas pelos agentes; custo e turnos de uma rodada multi são a soma dos agentes. `trace.txt` vem de uma rodada `multi` S1 bem-sucedida (se houver), com blocos `[Diagnosticador]`, `[Executor]`, `[Validador]`, cada um com até 8 linhas; sem rodada multi, comportamento do T1.

- [ ] **Step 1: Mover as 6 rodadas `*_1795…`**

Linhas do `runs.csv` com id terminando em `_1795\d{6}` vão para `descartados_2026-12-13/runs_descartadas.csv` (com cabeçalho), arquivos junto (`git mv`). `LEIAME.txt` no formato do de 07/11: "Rodadas avulsas do agente único feitas depois do lote experimental do T1, fora da comparação." `runs.csv` fica com 59 linhas de dados.

- [ ] **Step 2: Escrever `lab/test_analyze.py`**

Cria pasta temporária com `runs.csv` (uma linha `multi_r1-r2_1_100`, sucesso 1, TTR 90 s), `multi_r1-r2_1_100.diag1.jsonl|.audit` (3 linhas ALLOW), `.exec1` (2 ALLOW, 1 DENY), `.valid1` (1 ALLOW), cada jsonl com evento `result` (`total_cost_usd` 0.1, `num_turns` 5, `duration_ms` 30000). Aponta `analyze.LOGS`/`analyze.OUT` para ela e roda `main()`.

```python
tex = (out / 'resultados.tex').read_text(encoding='utf-8')
assert 'Multiagente & r1-r2 & 1 & 100\\%' in tex
assert '& 7,0 & 1 \\\\' in tex                  # 7 chamadas, 1 negada
assert 'Executor & 30,0 & 3,0' in tex
assert '\\custoMedio}{0,30}' in tex
assert '[Diagnosticador]' in (out / 'trace.txt').read_text(encoding='latin-1')
import painel; assert painel.listar(logs) == []  # rodadas multi ignoradas sem erro
print("analyze OK")
```

- [ ] **Step 3: Rodar e ver falhar**

Run: `python lab/test_analyze.py`
Expected: `AssertionError` na primeira asserção.

- [ ] **Step 4: Implementar em `lab/analyze.py`**

`calls(rid)` e o laço de custo/turnos passam por `arquivos_multi` quando `modo == 'multi'`; tempo por papel = `duration_ms/1000` do evento `result`; rótulo `{'llm': 'Agente LLM', 'multi': 'Multiagente', 'static': 'Script estático'}`.

- [ ] **Step 5: Rodar e ver passar; conferir os números do T1**

Run: `python lab/test_analyze.py && cd lab && python analyze.py`
Expected: `analyze OK`; a saída do `analyze.py` tem as linhas do T1 com $n$ 10/9/10 para o agente (como no relatório do T1).

- [ ] **Step 6: Commit**

```bash
git add -A lab/analyze.py lab/test_analyze.py lab/logs relatorio/resultados.tex relatorio/trace.txt
git commit -m "analyze: métricas multiagente e rodadas avulsas fora da comparação"
```

---

### Task 6: Relatório e documentação do T2

**Files:**
- Modify: `relatorio/relatorio.tex`, `relatorio/refs.bib`
- Modify: `README.md`, `PLAYBOOK.txt`, `empacotar.sh` (se houver caminho novo a excluir)

**Interfaces:**
- Consumes: macros de `resultados.tex` (Task 5): `\linhasResultados`, `\linhasPapeis`, `\ciclosMedios`, `\custoMedio`, `\turnosMedios`, `\modeloLLM`.

- [ ] **Step 1: Reescrever `relatorio.tex` para o T2** seguindo a estrutura do enunciado (p.1 Introdução + FCAPS e ciclo Thought→Action→Observation; p.2 arquitetura com figura agentes ↔ `mx` ↔ rede, ferramentas de coleta/atuação por papel, prompts e políticas; p.3 metodologia e resultados com trace dos três agentes, tabela por grupo e tabela por papel; p.4 análise crítica, conclusão, trabalhos futuros com human-in-the-loop e AgentGuard). Resumo e abstract ≤ 150 palavras cada. Números concretos só via macros; frases que dependem do resultado ficam marcadas `% TODO após rodadas na VM`.

- [ ] **Step 2: Conferir macros e tamanho do resumo**

Run: `grep -o '\\\\[a-zA-Z]*' relatorio/relatorio.tex | sort -u` comparado às macros definidas em `resultados.tex`; contar palavras de `resumo` e `abstract`.
Expected: toda macro usada é definida; ≤ 150 palavras cada.

- [ ] **Step 3: Atualizar `README.md` e `PLAYBOOK.txt`**

Listar `lab/agents/`, `lab/multi.sh`, os testes, o comando `lab/run.sh multi <enlace> 10` no laço de experimentos e os nomes de log por agente.

- [ ] **Step 4: Commit**

```bash
git add relatorio README.md PLAYBOOK.txt empacotar.sh
git commit -m "Relatório e documentação do T2"
```

---

## Depois do plano (na VM, pela dupla)

```bash
lab/test_mx.sh && bash lab/test_multi.sh
sudo python3 lab/lab.py start            # terminal 1
for s in r1-r2 r2-r4 h1-r1; do lab/run.sh multi $s 10; done
python3 lab/analyze.py                   # atualiza resultados.tex e trace.txt; resolver os TODO do relatório
```
