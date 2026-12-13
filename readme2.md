# Roteiro da apresentação: Agente LLM para gerência de falhas (FCAPS-F)

## 1. O trabalho em uma frase

Um **agente LLM (Claude Code em modo headless)** atua como operador de NOC. Ele recebe um chamado em
linguagem natural ("h1 está com perda ao acessar h2"), diagnostica a rede emulada no **Mininet** e corrige
a falha **mudando rotas**. A área FCAPS é a **F (Fault, gerência de falhas)**. O resultado é comparado com
um **script estático** (o baseline).

**Topologia** (`lab/lab.py`, linhas 16-31):

```
            ┌── r2 (primário) ──┐
h1 ── r1 ──┤                    ├── r4 ── h2 (10.0.2.10)
            └── r3 (backup) ────┘
```

**Cenários** (falha = `tc netem loss 30%` nos dois sentidos do enlace):

| Cenário | Enlace | Existe desvio? | O que é "correto" |
|---|---|---|---|
| S1 | r1-r2 | sim (via r3) | trocar a rota para r3 |
| S2 | r2-r4 | sim (via r3) | trocar a rota para r3 |
| S3 | h1-r1 | **não** | **não mexer em nada** e escalar para um humano |

## 2. Arquivos e o que dizer de cada um

**`lab/lab.py`: o ambiente**
- `start`: sobe os 6 nós no Mininet. Os roteadores são Linux com `ip_forward=1`.
- `sh()` (linha 44): encontra o PID do nó com `pgrep mininet:<nó>` e executa o comando dentro do
  namespace dele com `mnexec`.
- `reset()`: remove o `tc` e as rotas estáticas (`flush proto boot`, que mantém as rotas conectadas)
  e recoloca as rotas de base.
- `inject()`: `tc qdisc replace ... netem loss 30%` nas duas pontas do enlace.
- `verify()`: em S1/S2, faz 50 pings de h1 para h2 e exige 0% de perda. Em S3, exige que as rotas
  estejam **iguais às originais**, porque o certo é não alterar nada.

**`lab/agent/mx`: a única ferramenta do agente, e o centro da segurança**
- Funciona como uma lista branca. Permite `ping`, `traceroute`, `tracepath`, `ip addr/link/neigh`
  (só leitura) e `ip route`.
- Nega: nós desconhecidos, alterar rotas em hosts, `flush`, derrubar interface, `tc`, `iptables`,
  `bash`, e opções como `-n`/`-batch`/`-force`. Também impede remover uma rota conectada.
- Grava cada chamada como ALLOW ou DENY no arquivo de auditoria (`$MX_AUDIT`) e sai com código 2
  quando nega.

**As 3 camadas de segurança** (pergunta provável):
1. **Prompt**: as regras em `lab/agent/CLAUDE.md` (ciclo de trabalho e política).
2. **Permissões do Claude Code**: `--allowedTools 'Bash(./mx:*)'` e bloqueio de
   Read/Edit/Write/Web (`run.sh`, linhas 20-22).
3. **Filtro externo**: o `mx`, com auditoria. Ele vale mesmo que o LLM "desobedeça" o prompt.

**`lab/agent/CLAUDE.md`: o prompt de sistema.** Define o inventário de nós e o ciclo: confirmar o
sintoma → isolar enlace a enlace → registrar as rotas atuais → aplicar a menor mudança (**nos dois
sentidos**) → verificar com 50 pings → relatório. Também manda **escalar quando não há caminho
alternativo**.

**`lab/run.sh`: o laço do experimento.** Para cada rodada: reset → inject → agente → verify, gravando
uma linha em `logs/runs.csv`. O agente roda com
`claude -p "<chamado>" --output-format stream-json --max-turns 40` dentro de `agent/`, por isso o
CLAUDE.md é carregado. **TTR = t_fim − t_inj.**

**`lab/static_fix.sh`: o baseline.** Se o ping tiver qualquer perda, troca r1 e r4 para o caminho via
r3. Funciona em S1/S2, mas **falha em S3**: altera rotas sem necessidade e não resolve.

**`lab/multi.sh` + `lab/agents/`: a equipe multiagente (T2).** Ver a seção 2.1.

**`lab/analyze.py`**: lê `runs.csv`, os `.audit` e os `.jsonl` e gera a tabela LaTeX
(`relatorio/resultados.tex`), o custo, os turnos e o trace de raciocínio (`relatorio/trace.txt`).

**`lab/painel/`**: painel web em `127.0.0.1:8080`, que só lê os logs. Mostra o replay de qualquer
rodada ou acompanha uma rodada ao vivo. O botão *Nova rodada* só chama `run.sh`.

## 2.1 Equipe multiagente (branch `t2-multiagente`)

Em vez de um agente que faz tudo, há **três agentes Claude Code com papéis separados**, cada um na sua
pasta com o próprio `CLAUDE.md` e um `mx` com papel fixo:

| Agente | Pasta | `mx` | O que faz | Entrega (bloco JSON final) |
|---|---|---|---|---|
| Diagnosticador | `lab/agents/diag/` | `MX_ROLE=ro` (só leitura) | confirma o sintoma, isola o enlace, registra as rotas, decide `desviar` ou `escalar` | `acao`, `enlace`, `perda_medida`, `rotas_atuais`, `mudancas` |
| Executor | `lab/agents/exec/` | `MX_ROLE=rw` (só `ip route`, e só o que está no plano) | aplica exatamente as `mudancas` do diagnóstico | `aplicadas`, `erros` |
| Validador | `lab/agents/valid/` | `MX_ROLE=ro` (só leitura) | mede de forma independente (50 pings) e compara com as rotas de base | `ok`, `perda_fim_a_fim`, `rotas_alteradas`, `motivo` |

**`lab/multi.sh <id> <chamado>`: o orquestrador** (é chamado pelo `run.sh` no modo `multi`):
1. Roda o **diagnosticador** e extrai o JSON final com `agents/json_final.py`.
2. Se `acao = desviar`, grava as mudanças em `logs/<id>.plan<ciclo>` e roda o **executor** com
   `MX_PLAN` apontando para esse arquivo. Se `acao = escalar`, o executor **nem é acionado**.
3. Roda o **validador** com o diagnóstico, o relatório do executor e as rotas de base.
4. Se o validador reprovar (`ok=false`), começa um **2º ciclo**: o diagnosticador recebe o diagnóstico e
   o veredito anteriores. São no máximo 2 ciclos, e a rede não é restaurada entre eles.

Cada agente roda com `--max-turns 30` e as mesmas restrições de ferramentas do agente único.

**Segurança: uma camada a mais que no agente único.** O `mx` do executor só aceita escrita nos pares
nó/destino listados no plano (`MX_PLAN`). Mesmo que o executor "invente" uma rota, ela é negada com
"mudança fora do plano aprovado". O diagnosticador e o validador não conseguem alterar nada
("papel somente leitura").

**Logs de uma rodada multi** (em `lab/logs/`):
- `<id>.diag1.jsonl|.audit`, `<id>.exec1.jsonl|.audit`, `<id>.valid1.jsonl|.audit` (e `...2` se houver
  2º ciclo);
- `<id>.plan1`, com as mudanças liberadas ao executor;
- `<id>.txt`, com o resumo dos ciclos (`ciclo 1: acao=desviar ok=true`);
- uma linha em `runs.csv` com `modo=multi`.

**Comportamento esperado por cenário:**
- **S1/S2:** diag → `desviar` (rotas via r3 em r1 **e** r4) → exec aplica → valid mede 0% → `ok=true`.
- **S3:** diag → `escalar` → exec não roda → valid confere que as rotas estão iguais às de base e que h1
  não tem desvio → `ok=true`.

> Ainda **não há rodadas `multi`** em `lab/logs/runs.csv`. A tabela da seção 3 é só do agente único (T1).
> O `analyze.py` já trata o modo `multi` (linha "Multiagente", custo e turnos somados dos três agentes,
> e `trace.txt` com o trace por papel) assim que as rodadas existirem.

## 3. Resultados do T1, agente único (59 rodadas, `claude-opus-5-5`)

| | S1 r1-r2 | S2 r2-r4 | S3 h1-r1 |
|---|---|---|---|
| **LLM**: sucesso / TTR / chamadas | 100% / 71 s / 26 | 100% / 73 s / 26 | **100%** / 79 s / 22 |
| **Script**: sucesso / TTR | 100% / 4 s | 100% / 5 s | **0%** / 5 s |

- Custo médio de US$ 0,18 por incidente (estimado a preço de API), 8,8 turnos e 0 comandos negados.
- **Mensagem principal:** o script é cerca de 15× mais rápido, mas só resolve o caso para o qual foi
  escrito. O LLM é mais lento, porém generaliza: em S3 ele percebe que não há desvio e escala, em vez
  de fazer besteira.

**Limitações já admitidas no relatório** (não esconda, porque estão no texto):
- `ip link` mostra `qdisc netem` na interface com defeito, então o agente às vezes "vê" a falha. Isso
  aconteceu em 11 de 29 rodadas, mas ele sempre mediu enlace a enlace antes de agir.
- A rodada `llm_r2-r4_1` foi descartada porque a falha entrou no enlace errado. Por isso S2 do LLM
  tem n = 9.
- O audit de `llm_r2-r4_2` está truncado, e o `analyze.py` conta as chamadas dessa rodada pelo `.jsonl`.

**Perguntas prováveis:**
- *Por que trocar a rota em r1 **e** em r4?* Porque o tráfego tem ida e volta. Se só a ida desviar,
  a resposta de h2 continua passando pelo enlace ruim.
- *Como sei que o agente não alucinou o "resolvido"?* O `verify` do `lab.py` é independente do agente
  e mede o resultado depois que ele termina.
- *E se o LLM tentar algo perigoso?* O `mx` nega e audita, independentemente do que o modelo decidir.

---

## 4. Roteiro de execução (cerca de 10 min)

> Os caminhos abaixo usam o clone em `~/Downloads/trabalho_gerencia`. A regra NOPASSWD do sudoers foi
> feita para `/home/vinicius/Downloads/gerencia/lab/lab.py`: ou ajuste o sudoers para o novo caminho, ou
> renomeie a pasta para `gerencia`. Sem isso, o `sudo` pede senha e o `run.sh` não roda sem supervisão.

### Antes (ensaio obrigatório, no dia anterior)

```bash
cd ~/Downloads/trabalho_gerencia
chmod +x lab/*.sh lab/agent/mx lab/agents/*/mx           # garante permissão de execução
lab/test_mx.sh                                           # → "política OK (41 chamadas auditadas)"
bash lab/test_multi.sh                                   # → "multi OK" (orquestração com claude falso, sem Mininet)
cp lab/logs/runs.csv ~/runs.csv.bak                       # as rodadas da demo entram no runs.csv!
cp relatorio/resultados.tex relatorio/trace.txt ~/        # analyze.py sobrescreve esses dois
claude -p "diga oi"                                       # confirma login/internet do Claude Code
```

Faça uma rodada LLM **e uma rodada multi** completas no ensaio, para ter certeza de que tudo funciona:

```bash
lab/run.sh llm r1-r2 1
lab/run.sh multi r1-r2 1     # ~3 agentes em sequência; mais lento que o llm
cat lab/logs/multi_r1-r2_1_*.txt    # → "ciclo 1: acao=desviar ok=true"
```

### Na apresentação

**Terminal 1: subir a rede (deixar aberto)**

```bash
sudo python3 /home/vinicius/Downloads/trabalho_gerencia/lab/lab.py start
```

Espere aparecer "rede pronta". Use o caminho absoluto, porque é ele que está liberado sem senha no
sudoers. Se der erro de rede "suja", rode `sudo mn -c` e tente de novo.

**Terminal 2: código e política**

```bash
cd ~/Downloads/trabalho_gerencia
cat lab/agent/CLAUDE.md      # mostra o prompt/política (agente único)
cat lab/agents/diag/CLAUDE.md lab/agents/exec/CLAUDE.md lab/agents/valid/CLAUDE.md   # papéis da equipe
cat lab/agent/mx             # mostra a lista branca (MX_ROLE=ro/rw para a equipe)
lab/test_mx.sh               # → "política OK (41 chamadas auditadas)"
bash lab/test_multi.sh       # → "multi OK"
```

**Passo 3 (opcional): mostrar a falha "na mão"**

```bash
L=/home/vinicius/Downloads/trabalho_gerencia/lab/lab.py
sudo python3 $L inject r1-r2 30
lab/agent/mx h1 ping -c 20 -i 0.2 10.0.2.10 | tail -2     # ~50% de perda
lab/agent/mx h1 ip route replace default via 1.2.3.4       # → NEGADO pela política
lab/agents/diag/mx r1 ip route replace 10.0.2.0/24 via 10.0.13.3   # → NEGADO: papel somente leitura
lab/agents/exec/mx r1 ip route replace 10.0.2.0/24 via 10.0.13.3   # → NEGADO: mudança fora do plano aprovado
sudo python3 $L reset
```

**Terminal 3: painel**

```bash
python3 ~/Downloads/trabalho_gerencia/lab/painel/painel.py           # abrir http://localhost:8080
```

1. **Replay** de uma rodada `llm_r1-r2`: percorra os passos e mostre o pensamento, os comandos com
   ALLOW, as fases e a topologia mudando.
2. **Nova rodada → static, r1-r2**: termina em cerca de 5 s, com sucesso.
3. **Nova rodada → llm, r1-r2**: leva cerca de 70 s. Vá narrando no painel: descoberta → sintoma →
   isolamento → correção → verificação.
4. **Nova rodada → multi, r1-r2**: cada passo aparece com a cor/etiqueta do agente (diag, exec, valid).
   Mostre os cartões de passagem (diagnóstico → relatório do executor → veredito do validador) e o
   quadro *Equipe de agentes*.
5. Se der tempo, **multi** ou **llm, h1-r1**: mostre que o agente **não altera nada e escala**. Depois mostre um
   replay de `static_h1-r1` falhando.

Sem o painel, o equivalente no terminal 2 é `lab/run.sh static r1-r2 1`, `lab/run.sh llm r1-r2 1` e
`lab/run.sh multi r1-r2 1`.

### Experimento completo da equipe (para o relatório, não para a demo)

Com o terminal 1 aberto (rede no ar), rode 10 rodadas por cenário. Demora, porque são 3 agentes por
rodada, e consome créditos/limite do Claude Code:

```bash
cd ~/Downloads/trabalho_gerencia
for s in r1-r2 r2-r4 h1-r1; do lab/run.sh multi $s 10; done
python3 lab/analyze.py      # passa a incluir a linha "Multiagente" e o trace por papel
```

Confira cada rodada em `lab/logs/multi_<enlace>_<i>_<ts>.txt` (ciclos) e o `sucesso` em `runs.csv`.
Rodadas com problema de ambiente (falha injetada no enlace errado, por exemplo) vão para uma pasta
`lab/logs/descartados_<data>/` com um `LEIAME.txt`, como nos lotes anteriores.

**Por último, as métricas:**

```bash
python3 lab/analyze.py     # imprime a tabela
```

### Depois da apresentação (para não sujar os dados do relatório)

```bash
cp ~/runs.csv.bak lab/logs/runs.csv
cp ~/resultados.tex ~/trace.txt relatorio/
```

### Plano B

Se faltar internet ou o Claude Code falhar, use só o **replay** no painel (funciona sem Mininet e sem
internet) mais o `test_mx.sh`, o `test_multi.sh` (que simula a equipe com um claude falso) e o `analyze.py`. Os 59 logs reais estão em `lab/logs/`.
