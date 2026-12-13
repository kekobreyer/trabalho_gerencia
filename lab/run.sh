#!/bin/bash
# Executa N rodadas de um cenário: reset -> injeção da falha -> agente -> verificação.
#   ./run.sh llm|multi|static <enlace> <N> [perda%]      ex.: ./run.sh multi r1-r2 10
#   llm: agente único (agent/); multi: três agentes cooperando (multi.sh, agents/); static: static_fix.sh
# Resultados em logs/runs.csv (+ logs/<id>.jsonl|.txt e logs/<id>.audit; no multi, um par por agente)
set -eu
cd "$(dirname "$0")"
LAB="$PWD/lab.py"  # caminho absoluto: casa com a regra sudoers NOPASSWD (modo headless)
mode=$1 link=$2 n=$3 loss=${4:-30}
mkdir -p logs
[ -f logs/runs.csv ] || echo "id,modo,enlace,perda,t_inj,t_fim,sucesso" > logs/runs.csv
PROMPT="Chamado NOC: usuários em h1 relatam lentidão e perda de pacotes ao acessar o servidor h2 (10.0.2.10). Investigue e resolva."

for i in $(seq "$n"); do
  id=${mode}_${link}_${i}_$(date +%s)
  export MX_AUDIT=$PWD/logs/$id.audit
  sudo python3 "$LAB" reset
  sudo python3 "$LAB" inject "$link" "$loss"
  t0=$(date +%s.%N)
  if [ "$mode" = llm ]; then
    (cd agent && claude -p "$PROMPT" --permission-mode default --output-format stream-json --verbose --max-turns 40 \
      --allowedTools 'Bash(./mx:*)' \
      --disallowedTools Read Glob Grep Edit Write NotebookEdit WebFetch WebSearch) \
      > "logs/$id.jsonl" || true
  elif [ "$mode" = multi ]; then
    ./multi.sh "$id" "$PROMPT" > "logs/$id.txt" 2>&1
  else
    ./static_fix.sh > "logs/$id.txt" 2>&1 || true
  fi
  t1=$(date +%s.%N)
  ok=$(sudo python3 "$LAB" verify "$link")
  echo "$id,$mode,$link,$loss,$t0,$t1,$ok" | tee -a logs/runs.csv
done
