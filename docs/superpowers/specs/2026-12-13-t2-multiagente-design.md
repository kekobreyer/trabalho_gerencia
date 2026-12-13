# Trabalho II: agentes cooperativos para gerência de falhas (FCAPS-F)

## Intenção

O Trabalho II pede vários agentes LLM com acesso a CLI cooperando numa tarefa de gerência. O laboratório do
Trabalho I (Mininet, agente Claude Code único, ferramenta `mx` com política e auditoria, script estático como
baseline) já cobre a tarefa F: diagnosticar perda num enlace e desviar o tráfego. O T2 reaproveita esse
ambiente e troca o agente único por três agentes com papéis e permissões separados. O relatório mostra que
separar quem lê de quem escreve reduz o risco de um agente executar mudanças indevidas, e compara o custo
(tempo, comandos, sucesso) com o agente único e com o script estático.

## Objetivos

- Três agentes Claude Code em processos separados:
  - **Diagnosticador:** só leitura. Confirma o sintoma, isola o enlace defeituoso, registra as rotas atuais e
    entrega um diagnóstico estruturado com a ação proposta (ou "escalar" quando não há desvio).
  - **Executor:** único com permissão de escrita em rotas. Aplica a ação proposta no diagnóstico, nos dois
    sentidos do tráfego, sem refazer o diagnóstico.
  - **Validador:** só leitura. Confere fim a fim se a perda acabou (ou, no caso de escalada, que nenhuma
    rota mudou) e entrega um veredito estruturado.
- Laço de cooperação: se o validador reprovar, o caso volta ao diagnosticador junto com o diagnóstico anterior
  e o relatório do validador. No máximo 2 ciclos completos.
- Mesmos cenários do T1 (S1 r1-r2, S2 r2-r4, S3 h1-r1, perda de 30%), 10 rodadas por cenário no modo novo.
- Métricas por rodada: TTR (injeção até fim do último agente), sucesso pelo `lab.py verify`, número de
  comandos `mx` e negações, ciclos usados; e por agente: tempo e número de comandos.
- Relatório SBC atualizado para o T2 com três grupos: multiagente, agente único (dados do T1) e script estático.

## Não objetivos

- Trocar a tarefa FCAPS ou a topologia.
- Refazer as rodadas do T1: os dados de `logs/runs.csv` continuam valendo como comparação.
- LangGraph, CrewAI ou subagentes do Claude Code.
- AgentGuard implementado: entra no relatório como trabalho futuro / camada adicional.

## Anti-objetivos (falha mesmo funcionando)

- Diagnosticador ou validador conseguirem alterar a rede por qualquer caminho (a separação não pode depender
  só do prompt).
- Quebrar a reprodução das rodadas do T1 (`analyze.py`, painel em replay).
- O executor diagnosticar e decidir sozinho: aí a separação de papéis vira enfeite.

## Restrições

- Mininet só roda na VM Ubuntu; no Windows dá para checar a política (`test_mx.sh`, `MX_DRYRUN`) e o
  `analyze.py` sobre logs existentes, não rodar o experimento.
- Os agentes não podem ler nem escrever arquivos (Read/Write/Edit bloqueados). A passagem do diagnóstico entre
  agentes é feita pelo `run.sh`, extraindo o texto final de um agente do stream-json e colocando no prompt do
  próximo.

## Abordagens consideradas

- **A. Três processos em sequência orquestrados pelo `run.sh` (escolhida).** Cada agente é um `claude -p`
  em sua própria pasta, com seu `CLAUDE.md` e seu `mx`. A separação de permissões é imposta fora do modelo.
  Custo: a ordem de cooperação é fixa no script.
- **B. Coordenador Claude Code com subagentes.** Cooperação nativa, mas os subagentes dividem a sessão e as
  permissões de shell; a separação leitura/escrita dependeria do prompt. Logs aninhados. Descartada.
- **C. LangGraph/CrewAI.** Reescreveria o laboratório e perderia a comparação com o T1. Descartada.

## Desenho

### Pastas e ferramentas

```
lab/agents/diag/CLAUDE.md   papel e ciclo do diagnosticador + formato do diagnóstico
lab/agents/diag/mx          wrapper: MX_ROLE=ro exec ../../agent/mx "$@"
lab/agents/exec/CLAUDE.md   papel do executor
lab/agents/exec/mx          wrapper: MX_ROLE=rw exec ../../agent/mx "$@"
lab/agents/valid/CLAUDE.md  papel do validador + formato do veredito
lab/agents/valid/mx         wrapper: MX_ROLE=ro exec ../../agent/mx "$@"
```

- `lab/agent/mx` ganha a variável `MX_ROLE`:
  - `ro` (diagnosticador e validador): o ramo de escrita de `ip route` (`add|replace|change|del`) é negado com a
    mensagem "papel somente leitura".
  - `rw` (executor): só `ip route` (leitura e escrita) é aceito; `ping`, `traceroute`, `tracepath` e
    `ip addr|link|neigh` são negados, para o executor não diagnosticar. Além disso, toda escrita precisa constar
    do plano aprovado: o `run.sh` grava as `mudancas` do diagnóstico em `MX_PLAN` (um arquivo, uma linha
    `<nó> <rota>` por mudança) e o `mx` nega qualquer `add|replace|change` cujo par nó/destino não esteja nele.
    `del` só é aceito para destinos do plano (necessário para reverter).
  - sem a variável: comportamento do T1 (o agente único continua funcionando).
- O papel fica fixo no wrapper, um arquivo que o agente não pode editar. Como `--allowedTools 'Bash(./mx:*)'`
  exige que o comando comece por `./mx`, o agente não consegue prefixar outra variável de ambiente.
- O audit registra o papel: o `run.sh` aponta `MX_AUDIT` para um arquivo por agente (abaixo), sem mudar o
  formato da linha, para o painel e o `analyze.py` continuarem lendo os audits do T1.

### Estado da rede entre ciclos

A rede não é restaurada entre ciclos. O diagnosticador do ciclo 2 recebe o diagnóstico e o veredito do
ciclo 1, mede a rede como está e propõe `mudancas` a partir do estado atual (`rotas_atuais` = rotas no
início daquele ciclo). Para a checagem de "nada mudou" no caso de escalada, o `run.sh` passa ao validador as
rotas de base registradas pelo diagnosticador do ciclo 1.

### Contratos entre agentes

O texto final de cada agente termina com um bloco JSON cercado por ```` ```json ````:

- Diagnosticador: `{"acao": "desviar" | "escalar", "enlace": "r1-r2", "perda_medida": 30,
  "rotas_atuais": {"r1": "...", ...}, "mudancas": [{"no": "r1", "rota": "10.0.2.0/24 via 10.0.13.3"}, ...],
  "justificativa": "..."}`
- Executor: `{"aplicadas": [{"no": "r1", "comando": "ip route replace ..."}], "erros": ["..."]}`
- Validador: `{"ok": true | false, "perda_fim_a_fim": 0, "rotas_alteradas": [...], "motivo": "..."}`

O validador sempre mede a perda fim a fim. Com `acao == "desviar"`, `ok` exige 0% de perda. Com
`acao == "escalar"`, `ok` exige rotas iguais às de base **e** que o validador confirme, pelas tabelas de rotas,
que não existe caminho alternativo para o enlace citado (ex.: h1 tem uma única rota padrão via r1). Assim, uma
escalada indevida em r1-r2 ou r2-r4 é reprovada e volta ao diagnosticador.

O `run.sh` extrai o último bloco JSON com um trecho curto de Python (`json` da stdlib). JSON ausente ou
inválido conta como falha daquele agente: diagnóstico inválido encerra o ciclo; veredito inválido conta
como reprovação.

### Orquestração (`run.sh multi <enlace> <N> [perda]`)

Para cada rodada: reset → inject → t0 → ciclo k = 1..2:

1. Diagnosticador com o chamado (mesmo texto do T1) e, se k = 2, o diagnóstico e o veredito anteriores.
2. Se `acao == "desviar"`: executor com o chamado + JSON do diagnóstico (e `MX_PLAN` gravado). Se `escalar`:
   executor não roda.
3. Validador com o chamado + diagnóstico + JSON do executor (ou "executor sem relatório" se ele falhou ou
   estourou o limite de turnos). O validador roda mesmo com o executor falhando: é ele quem diz o estado real.
4. `ok == true` → fim; senão próximo ciclo.

→ t1 → `lab.py verify` → linha em `logs/runs.csv` com `modo=multi`.

`runs.csv` mantém as colunas atuais. Ciclos usados e dados por agente saem dos arquivos de log.

### Logs

Rodada `multi_<enlace>_<i>_<ts>` gera `logs/<id>.<papel><k>.jsonl` e `logs/<id>.<papel><k>.audit`
(ex.: `multi_r1-r2_1_1797000000.diag1.jsonl`). O `analyze.py` agrega os arquivos de uma rodada pelo prefixo.

### Métricas e relatório

- `analyze.py` passa a gerar linhas para `multi` na tabela (TTR, sucesso, comandos, negações) e uma tabela por
  papel (tempo e comandos médios), custo e turnos somados por rodada, e um `trace.txt` com o raciocínio dos
  três agentes de uma rodada S1 bem-sucedida, cada linha marcada com o papel.
- `relatorio.tex` (sobrescrito; o T1 fica no histórico do git e na entrega anterior): título
  "Uso de Agentes de Execução Baseados em LLMs (Estilo Claude Code) para Gerenciamento Autônomo de Redes no
  Modelo FCAPS" (já é o do T1), resumo/abstract ≤ 150 palavras, arquitetura com diagrama
  agentes ↔ `mx` ↔ rede, políticas por papel, resultados com os três grupos, análise crítica (alucinação ao
  executar comandos, agentes × scripts fixos), trabalhos futuros (human-in-the-loop, AgentGuard). Alvo de 4
  páginas, com até 6 se o professor confirmar.

- Grupo "agente único": as 29 rodadas LLM do relatório do T1. As 6 rodadas posteriores (ids `*_1795…`) ficam
  fora da comparação.

### Testes

- `test_mx.sh` ganha casos com `MX_ROLE=ro`: leitura permitida, `ip route replace/add/del` negados; e com
  `MX_ROLE=rw`: escrita fora de `MX_PLAN` negada, escrita do plano permitida, `ping` negado; sem `MX_ROLE`,
  os casos do T1 inalterados.
- Um teste do extrator de JSON (texto com bloco válido, sem bloco, com bloco inválido).
- Rodar o experimento completo é tarefa da dupla na VM.

## Fica a cargo de quem implementar

- Texto exato dos três `CLAUDE.md` (partindo do `lab/agent/CLAUDE.md` do T1).
- `--max-turns` por agente (o T1 usava 40 para o agente único).
- Escolha da rodada usada no `trace.txt`.

## Decisões minhas (para conferir)

- O painel não ganha suporte às rodadas multiagente nesta etapa; só não pode quebrar com os arquivos novos.
- Executor não roda quando o diagnóstico é "escalar"; o validador roda mesmo assim e confere que nada mudou.
- 2 ciclos no máximo; a rede não é restaurada entre ciclos.
- Executor limitado a `ip route` e às mudanças do plano (`MX_PLAN`), imposto pelo `mx`.
- Escalada só é aprovada se o validador confirmar que não há desvio.
- `relatorio.tex` sobrescrito para o T2.
- As 6 rodadas `*_1795…` do `runs.csv` ficam fora do grupo "agente único".
- Branch `t2-multiagente` para o trabalho.
