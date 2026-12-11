#!/usr/bin/env python3
"""Ambiente controlado (Mininet) para o cenário FCAPS-F.

  sudo python3 lab.py start                    # sobe a rede e bloqueia (Ctrl-C encerra)
  sudo python3 lab.py reset                    # remove falhas e restaura as rotas de base
  sudo python3 lab.py inject <enlace> <perda%> # ex.: r1-r2 30  (tc netem nos dois sentidos)
  sudo python3 lab.py verify <enlace>          # imprime 1 (reparo correto) ou 0

Topologia: h1 - r1 = (r2 primário | r3 backup) = r4 - h2
"""
import re
import signal
import subprocess
import sys

LINKS = [  # (a, b, ip_a, ip_b) -- a ordem define os nomes de interface (nó-ethN)
    ('h1', 'r1', '10.0.1.10/24', '10.0.1.1/24'),
    ('r1', 'r2', '10.0.12.1/24', '10.0.12.2/24'),
    ('r1', 'r3', '10.0.13.1/24', '10.0.13.3/24'),
    ('r2', 'r4', '10.0.24.2/24', '10.0.24.4/24'),
    ('r3', 'r4', '10.0.34.3/24', '10.0.34.4/24'),
    ('r4', 'h2', '10.0.2.1/24', '10.0.2.10/24'),
]
ROUTES = {  # rotas de base: tráfego h1<->h2 pelo caminho primário (r2)
    'h1': ['default via 10.0.1.1'],
    'h2': ['default via 10.0.2.1'],
    'r1': ['10.0.2.0/24 via 10.0.12.2'],
    'r2': ['10.0.2.0/24 via 10.0.24.4', '10.0.1.0/24 via 10.0.12.1'],
    'r3': ['10.0.2.0/24 via 10.0.34.4', '10.0.1.0/24 via 10.0.13.1'],
    'r4': ['10.0.1.0/24 via 10.0.24.2'],
}
REROUTABLE = {'r1-r2', 'r2-r4'}  # falhas contornáveis pelo backup via r3


def ifaces():
    """{'r1-r2': ('r1-eth1', 'r2-eth0'), ...} seguindo a numeração do Mininet."""
    n, out = {}, {}
    for a, b, *_ in LINKS:
        out[f'{a}-{b}'] = (f'{a}-eth{n.get(a, 0)}', f'{b}-eth{n.get(b, 0)}')
        n[a], n[b] = n.get(a, 0) + 1, n.get(b, 0) + 1
    return out


def sh(node, cmd):
    try:
        pid = subprocess.check_output(['pgrep', '-f', f'mininet:{node}$'], text=True).split()[0]
    except subprocess.CalledProcessError:
        sys.exit(f'erro: nó "{node}" não encontrado -- a rede está no ar? '
                 f'(rode em outro terminal: sudo python3 lab.py start)')
    return subprocess.run(['mnexec', '-a', pid, 'sh', '-c', cmd],
                          capture_output=True, text=True).stdout


def reset():
    for link, intfs in ifaces().items():
        for node, intf in zip(link.split('-'), intfs):
            sh(node, f'tc qdisc del dev {intf} root 2>/dev/null')
    for node, routes in ROUTES.items():
        sh(node, 'ip route flush proto boot')  # remove tudo que não é rota conectada
        for r in routes:
            sh(node, f'ip route add {r}')


def inject(link, loss):
    for node, intf in zip(link.split('-'), ifaces()[link]):
        sh(node, f'tc qdisc replace dev {intf} root netem loss {loss}%')


def routes_ok():
    for node, routes in ROUTES.items():
        cur = {tuple(l.split()[:3]) for l in sh(node, 'ip -4 route show proto boot').splitlines()}
        if cur != {tuple(r.split()[:3]) for r in routes}:
            return False
    return True


def verify(link):
    if link not in REROUTABLE:
        return routes_ok()  # sem caminho alternativo: o correto é não alterar nada e escalar
    out = sh('h1', 'ping -q -c 50 -i 0.1 -W 1 10.0.2.10')
    m = re.search(r'([\d.]+)% packet loss', out)
    return m is not None and float(m.group(1)) == 0


def start():
    from mininet.net import Mininet
    from mininet.node import Node

    class Router(Node):
        def config(self, **params):
            super().config(**params)
            self.cmd('sysctl -qw net.ipv4.ip_forward=1')

    net = Mininet(controller=None)
    for name in ROUTES:
        net.addHost(name, ip=None, cls=Router if name.startswith('r') else None)
    for a, b, ipa, ipb in LINKS:
        net.addLink(a, b, params1={'ip': ipa}, params2={'ip': ipb})
    net.start()
    try:
        reset()
        print('rede pronta; Ctrl-C para encerrar', flush=True)
        signal.pause()
    except KeyboardInterrupt:
        pass
    finally:
        net.stop()


if __name__ == '__main__':
    cmd, *args = sys.argv[1:] or ['help']
    if cmd == 'start':
        start()
    elif cmd == 'reset':
        reset()
    elif cmd == 'inject':
        inject(*args)
    elif cmd == 'verify':
        print(int(verify(args[0])))
    else:
        print(__doc__)
