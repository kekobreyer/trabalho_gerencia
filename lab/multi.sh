#!/bin/bash
# multi.sh <id> <chamado>: uma rodada com três agentes cooperando (até 2 ciclos).
#   diagnosticador (só leitura) -> executor (só as mudanças do diagnóstico) -> validador (só leitura)
# Se o validador reprovar, o caso volta ao diagnosticador com o diagnóstico e o veredito anteriores.
# A rede não é restaurada entre ciclos.
# Logs: $MULTI_LOGS/<id>.<papel><ciclo>.jsonl|.audit e <id>.plan<ciclo> (mudanças liberadas ao executor).
# Variáveis: CLAUDE_BIN (padrão claude), PYTHON (padrão python3), MULTI_LOGS (padrão logs).
set -u
cd "$(dirname "$0")"
id=$1 chamado=$2
mkdir -p "${MULTI_LOGS:-logs}"
LOGS=$(cd "${MULTI_LOGS:-logs}" && pwd)
CLAUDE=${CLAUDE_BIN:-claude} PY=${PYTHON:-python3} J=$PWD/agents/json_final.py

agente() {  # agente <papel> <ciclo> <prompt>
  (cd "agents/$1" && MX_AUDIT="$LOGS/$id.$1$2.audit" "$CLAUDE" -p "$3" --permission-mode default \
    --output-format stream-json --verbose --max-turns 30 --allowedTools 'Bash(./mx:*)' \
    --disallowedTools Read Glob Grep Edit Write NotebookEdit WebFetch WebSearch) > "$LOGS/$id.$1$2.jsonl" || true
}
final() { "$PY" "$J" "$LOGS/$id.$1.jsonl" "${@:2}"; }  # final <papel><ciclo> [--campo X | --plano]

base= anterior=
for k in 1 2; do
  p=$chamado
  [ -n "$anterior" ] && p+=$'\n\nCiclo anterior (a rede pode ter sido alterada por ele):\n'"$anterior"
  agente diag $k "$p"
  diag=$(final diag$k) || { echo "ciclo $k: diagnóstico sem JSON válido"; break; }
  [ -n "$base" ] || base=$(final diag$k --campo rotas_atuais)
  acao=$(final diag$k --campo acao)

  relatorio_exec="executor não acionado (diagnóstico: $acao)"
  if [ "$acao" = desviar ]; then
    final diag$k --plano > "$LOGS/$id.plan$k"
    MX_PLAN="$LOGS/$id.plan$k" agente exec $k "$chamado"$'\n\nDiagnóstico:\n'"$diag"
    relatorio_exec=$(final exec$k) || relatorio_exec="executor sem relatório"
  fi

  agente valid $k "$chamado"$'\n\nDiagnóstico:\n'"$diag"$'\n\nRelatório do executor:\n'"$relatorio_exec"$'\n\nRotas de base (antes de qualquer mudança):\n'"$base"
  ok=$(final valid$k --campo ok) || ok=false
  echo "ciclo $k: acao=$acao ok=$ok"
  [ "$ok" = true ] && break
  anterior="Diagnóstico: $diag"$'\n'"Veredito do validador: $(final valid$k || echo 'validador sem veredito')"
done
exit 0
