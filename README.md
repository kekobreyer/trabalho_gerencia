# Agentes LLM cooperativos para gerência de falhas (FCAPS-F) — laboratório + relatório SBC

```
lab/lab.py          topologia Mininet + reset / injeção de falha (tc netem) / verificação
lab/agent/CLAUDE.md política e instruções do agente único (lidas pelo Claude Code)
lab/agent/mx        única ferramenta dos agentes: filtro de política + auditoria + mnexec
lab/agents/         equipe multiagente: diag/ (diagnosticador), exec/ (executor), valid/ (validador),
                    cada um com seu CLAUDE.md e um mx com o papel fixo; json_final.py lê o JSON final
lab/multi.sh        orquestra uma rodada da equipe (até 2 ciclos diagnóstico -> execução -> validação)
lab/static_fix.sh   baseline de automação estática
lab/run.sh          laço de experimentos -> lab/logs/runs.csv
lab/analyze.py      métricas -> relatorio/resultados.tex e relatorio/trace.txt
lab/test_mx.sh      checagem da política do mx e dos papéis (roda sem Mininet)
lab/test_multi.sh   checagem da orquestração com um claude falso (test_stub/; roda sem Mininet)
lab/test_*.py       checagem do extrator de JSON, do analyze.py e do painel
lab/painel/         painel gráfico: acompanha as decisões do agente único, da equipe e do script, ao vivo ou em replay
relatorio/          relatorio.tex + refs.bib (modelo SBC)
```

## Rodar (VM Ubuntu 22.04/24.04; Mininet não roda no Windows)

```bash
sudo apt install -y mininet nodejs npm traceroute && sudo npm i -g @anthropic-ai/claude-code
claude   # login uma vez; o usuário precisa de sudo sem senha (mx usa sudo mnexec)
chmod +x lab/*.sh lab/agent/mx lab/agents/*/mx && lab/test_mx.sh && bash lab/test_multi.sh
sudo python3 lab/lab.py start          # terminal 1, deixar aberto
```

Terminal 2:

```bash
for s in r1-r2 r2-r4 h1-r1; do lab/run.sh multi $s 10; done   # llm e static: mesmos modos do T1
python3 lab/analyze.py
```

## Painel gráfico (acompanhar as decisões do agente)

```bash
python3 lab/painel/painel.py          # abrir http://localhost:8080 no navegador
```

- **Replay:** escolha qualquer rodada de `lab/logs/` e use ▶ para reproduzi-la passo a passo. Funciona sem Mininet.
- **Ao vivo:** com `sudo python3 lab/lab.py start` aberto em outro terminal, o botão *Nova rodada* executa
  `lab/run.sh <modo> <enlace> 1 <perda>` e o painel acompanha a rodada enquanto o agente trabalha. Rodadas iniciadas
  pelo terminal com o `run.sh` também aparecem sozinhas na lista, marcadas como *ao vivo*.
- Mostra: o pensamento do agente, cada comando com o veredito das camadas de segurança (bloqueio do Claude Code e
  ALLOW/DENY do `mx`), a fase do ciclo (descoberta → sintoma → isolamento → correção → verificação → relatório),
  as perdas medidas em cada enlace, o caminho de ida e volta do tráfego e as rotas alteradas.
- Clique em um passo para ver a topologia como estava naquele momento.
- Nas rodadas da equipe multiagente, cada passo leva a cor e a etiqueta do agente que o executou, os cartões de
  passagem mostram o diagnóstico, o relatório do executor e o veredito do validador, e o quadro *Equipe de agentes*
  mostra quem está atuando, o estado de cada um e seus comandos e negações.
- A fase de cada passo é classificada pelo painel a partir do comando, não pelo agente.
- O painel só lê os logs. A única ação que ele executa é o `run.sh`, e só escuta em `127.0.0.1`.

## Relatório

`relatorio/` contém o artigo no modelo SBC (`relatorio.tex`, `refs.bib`) e os arquivos gerados pelo
`lab/analyze.py` (`resultados.tex` com a tabela e as macros, `trace.txt` com o log de raciocínio).
Para compilar (Overleaf ou local, com pdfLaTeX), junte `sbc-template.sty` e `sbc.bst` do modelo
"SBC Conferences Template". O PDF compilado está em `relatorio/relatorio.pdf`.

## Dados

- `lab/logs/runs.csv`: todas as rodadas. O lote do T1 (13/10/2026: 30 do script, 29 do agente único) e o
  lote do T2 (13/12/2026, a partir das 15:28: script, agente único e equipe, `modo=multi`). O relatório do
  T2 compara só o lote de 13/12 (`LOTE_DESDE` no `analyze.py`); as duas rodadas de ensaio das 15:24/15:26
  ficam fora. Uma rodada da equipe gera `logs/<id>.<papel><ciclo>.jsonl|.audit`
  (papel `diag`, `exec` ou `valid`), `logs/<id>.plan<ciclo>` (mudanças liberadas ao executor) e
  `logs/<id>.txt` (resumo dos ciclos).
- Rodadas em que a conta do Claude Code estava no limite de uso (o `.jsonl` tem `rate_limit_event` com
  `status: rejected` e o agente não chega a chamar o `mx`) são descartadas automaticamente pelo
  `analyze.py`. Em 13/12 isso atingiu 7 rodadas do agente único e as 10 da equipe em S2 (r2-r4), a partir
  das 16:35. Para completar S2: `lab/run.sh llm r2-r4 7 && lab/run.sh multi r2-r4 10` e
  `python3 lab/analyze.py`.
- `python3 lab/analyze.py [id]` gera as tabelas e o `trace.txt`; sem `id`, o trace é o da rodada
  `TRACE_PADRAO` (S1 da equipe, TTR perto da mediana).
- `lab/logs/descartados_2026-12-13/`: rodadas avulsas do agente único feitas depois do lote experimental.
- `lab/logs/descartados_2026-10-14/`: lote de teste em campo com rede ruim, fora do experimento.
- `lab/logs/descartados_2026-11-07/`: uma rodada de S2 em que a falha não foi injetada no enlace previsto e
  uma rodada de teste do painel (motivos no `LEIAME.txt`).
- O audit de `llm_r2-r4_2` está truncado; o `analyze.py` conta as chamadas dessa rodada pelo `.jsonl`.

## Pacote de entrega

```bash
./empacotar.sh        # gera ../gerencia.zip (sem caches, logs do painel e arquivos de planejamento)
```
