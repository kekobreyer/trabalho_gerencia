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
echo "política OK ($(wc -l < "$MX_AUDIT") chamadas auditadas)"
