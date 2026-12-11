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

**`lab/analyze.py`**: lê `runs.csv`, os `.audit` e os `.jsonl` e gera a tabela LaTeX
(`relatorio/resultados.tex`), o custo, os turnos e o trace de raciocínio (`relatorio/trace.txt`).

**`lab/painel/`**: painel web em `127.0.0.1:8080`, que só lê os logs. Mostra o replay de qualquer
rodada ou acompanha uma rodada ao vivo. O botão *Nova rodada* só chama `run.sh`.

## 3. Resultados (59 rodadas, `claude-opus-5-5`)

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

### Antes (ensaio obrigatório, no dia anterior)

```bash
cd ~/Downloads/gerencia
cp lab/logs/runs.csv ~/runs.csv.bak                       # as rodadas da demo entram no runs.csv!
cp relatorio/resultados.tex relatorio/trace.txt ~/        # analyze.py sobrescreve esses dois
claude -p "diga oi"                                       # confirma login/internet do Claude Code
```

Faça uma rodada LLM completa no ensaio (passo 4 abaixo) para ter certeza de que tudo funciona.

### Na apresentação

**Terminal 1: subir a rede (deixar aberto)**

```bash
sudo python3 /home/vinicius/Downloads/gerencia/lab/lab.py start
```

Espere aparecer "rede pronta". Use o caminho absoluto, porque é ele que está liberado sem senha no
sudoers. Se der erro de rede "suja", rode `sudo mn -c` e tente de novo.

**Terminal 2: código e política**

```bash
cd ~/Downloads/gerencia
cat lab/agent/CLAUDE.md      # mostra o prompt/política
cat lab/agent/mx             # mostra a lista branca
lab/test_mx.sh               # → "política OK (16 chamadas auditadas)"
```

**Passo 3 (opcional): mostrar a falha "na mão"**

```bash
L=/home/vinicius/Downloads/gerencia/lab/lab.py
sudo python3 $L inject r1-r2 30
lab/agent/mx h1 ping -c 20 -i 0.2 10.0.2.10 | tail -2     # ~50% de perda
lab/agent/mx h1 ip route replace default via 1.2.3.4       # → NEGADO pela política
sudo python3 $L reset
```

**Terminal 3: painel**

```bash
python3 ~/Downloads/gerencia/lab/painel/painel.py           # abrir http://localhost:8080
```

1. **Replay** de uma rodada `llm_r1-r2`: percorra os passos e mostre o pensamento, os comandos com
   ALLOW, as fases e a topologia mudando.
2. **Nova rodada → static, r1-r2**: termina em cerca de 5 s, com sucesso.
3. **Nova rodada → llm, r1-r2**: leva cerca de 70 s. Vá narrando no painel: descoberta → sintoma →
   isolamento → correção → verificação.
4. Se der tempo, **llm, h1-r1**: mostre que o agente **não altera nada e escala**. Depois mostre um
   replay de `static_h1-r1` falhando.

Sem o painel, o equivalente no terminal 2 é `lab/run.sh static r1-r2 1` e `lab/run.sh llm r1-r2 1`.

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
internet) mais o `test_mx.sh` e o `analyze.py`. Os 59 logs reais estão em `lab/logs/`.
