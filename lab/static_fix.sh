#!/bin/bash
# Baseline "automação tradicional": se h1->h2 perde pacotes, troca o caminho primário (r2) pelo backup (r3) nos dois sentidos. Usa o mesmo mx (mesma política e auditoria do agente).
mx=$(dirname "$0")/agent/mx
loss=$($mx h1 ping -q -c 20 -i 0.2 10.0.2.10 | grep -oP '[\d.]+(?=% packet loss)')
echo "perda fim-a-fim: ${loss}%"
if [ "${loss%.*}" -gt 0 ]; then
  $mx r1 ip route replace 10.0.2.0/24 via 10.0.13.3
  $mx r4 ip route replace 10.0.1.0/24 via 10.0.34.3
  echo "rotas trocadas para o backup via r3"
fi
