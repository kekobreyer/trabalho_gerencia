#!/bin/bash
# Checagem da política do mx sem Mininet (MX_DRYRUN=1).
export MX_DRYRUN=1 MX_AUDIT=$(mktemp)
mx=$(dirname "$0")/agent/mx
ok()  { "$mx" "$@" >/dev/null 2>&1 || { echo "FALHOU (deveria permitir): $*"; exit 1; }; }
nok() { "$mx" "$@" >/dev/null 2>&1 && { echo "FALHOU (deveria negar): $*"; exit 1; }; }

ok  h1 ping -c 20 -i 0.2 10.0.2.10
ok  r1 ip route
ok  r1 ip -s link
ok  r2 ip addr show
ok  r1 ip route replace 10.0.2.0/24 via 10.0.13.3
ok  r4 ip route get 10.0.1.10
ok  r1 traceroute -n 10.0.2.10
nok r9 ip route
nok h1 ip route replace default via 10.0.1.2
nok r1 ip route flush all
nok r1 ip link set r1-eth1 down
nok r1 ip addr del 10.0.12.1/24 dev r1-eth1
nok r1 ip -n x route
nok r1 tc qdisc del dev r1-eth1 root
nok r1 iptables -F
nok r1 bash -c id

# papéis do T2: diagnosticador/validador (ro) e executor (rw, só o plano aprovado)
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

# wrappers das pastas dos agentes: o papel é fixo no arquivo
A=$(dirname "$0")/agents
"$A/diag/mx"  r1 ip route replace 10.0.2.0/24 via 10.0.13.3 >/dev/null 2>&1 && { echo "FALHOU: diag escreveu"; exit 1; }
"$A/valid/mx" r1 ip route add 10.0.2.0/24 via 10.0.13.3     >/dev/null 2>&1 && { echo "FALHOU: valid escreveu"; exit 1; }
"$A/exec/mx"  h1 ping -c 1 10.0.2.10                         >/dev/null 2>&1 && { echo "FALHOU: exec pingou"; exit 1; }
MX_ROLE=rw "$A/diag/mx" r1 ip route replace 10.0.2.0/24 via 10.0.13.3 >/dev/null 2>&1 && { echo "FALHOU: papel sobrescrito"; exit 1; }
"$A/diag/mx" r1 ip route >/dev/null 2>&1 || { echo "FALHOU: diag não leu"; exit 1; }

# opções globais do ip: só a lista fechada (o iproute2 aceita prefixos e "--")
nok r1 ip --batch - r show
nok r1 ip -ba - r show
nok r1 ip -ne x r show
nok r1 ip -fo r show
ok  r1 ip -br addr
ok  r1 ip -4 route show
echo "política OK ($(wc -l < "$MX_AUDIT") chamadas auditadas)"
