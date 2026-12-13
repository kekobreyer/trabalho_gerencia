#!/bin/bash
# Checagem da orquestração dos três agentes sem Mininet e sem LLM (claude falso em test_stub/).
cd "$(dirname "$0")"
export MX_DRYRUN=1 CLAUDE_BIN=$PWD/test_stub/claude
falha() { echo "FALHOU ($cen): $1"; exit 1; }

rodar() {  # rodar <cenário>: executa multi.sh e deixa os logs em $L
  cen=$1 L=$(mktemp -d)
  STUB_CENARIO=$cen STUB_LOG=$L/stub.log MULTI_LOGS=$L ./multi.sh t "chamado de teste" > "$L/saida.txt" 2>&1 \
    || falha "multi.sh saiu com erro"
}
tem()    { [ -e "$L/$1" ] || falha "falta $1"; }
naotem() { ! ls "$L"/$1 >/dev/null 2>&1 || falha "não devia existir $1"; }
prompt() { awk -v a="=== $1" '/^=== /{on = ($0 == a)} on' "$L/stub.log"; }  # prompt recebido pelo agente

rodar ok1
for f in t.diag1.jsonl t.exec1.jsonl t.valid1.jsonl t.diag1.audit t.exec1.audit t.valid1.audit; do tem $f; done
naotem 't.*2.*'
[ "$(wc -l < "$L/t.plan1")" -eq 2 ] || falha "plan1 deveria ter 2 linhas"
grep -q ' ALLOW r1 ip route replace' "$L/t.exec1.audit" || falha "executor não conseguiu aplicar o plano"
prompt exec1 | grep -q '"mudancas"' || falha "executor não recebeu o diagnóstico"

rodar ok2
for f in t.diag2.jsonl t.exec2.jsonl t.valid2.jsonl; do tem $f; done
prompt diag2 | grep -q 'VEREDITO-CICLO-1' || falha "diag2 não recebeu o veredito do ciclo 1"

rodar escalar
naotem 't.exec*'
prompt valid1 | grep -qi 'rotas de base' || falha "validador não recebeu as rotas de base"

rodar exec_mudo
tem t.valid1.jsonl
prompt valid1 | grep -q 'executor sem relatório' || falha "validador não foi avisado da falha do executor"

echo "multi OK"
