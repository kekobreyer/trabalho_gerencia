#!/usr/bin/env python3
"""Painel gráfico para acompanhar as decisões do agente único, da equipe multiagente e do script
(ao vivo ou em replay).

  python3 lab/painel/painel.py [--porta 8080] [--logs lab/logs]
  -> abrir http://localhost:8080

Lê somente os arquivos que o run.sh já produz:
  logs/<id>.jsonl  saída stream-json do Claude Code (pensamento, ações, observações)
  logs/<id>.audit  log de auditoria do mx (cada comando, ALLOW/DENY, com carimbo de tempo)
  logs/<id>.<papel><ciclo>.jsonl|.audit  o mesmo, por agente da equipe (papel diag, exec ou valid)
  logs/<id>.txt    saída do baseline estático
  logs/runs.csv    resultado da verificação automática de cada rodada
O botão "Nova rodada" apenas chama ./run.sh <modo> <enlace> 1 <perda> (exige o lab.py start aberto).
"""
import argparse
import csv
import ipaddress
import json
import re
import subprocess
import sys
import time
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

AQUI = Path(__file__).resolve().parent
LAB = AQUI.parent
sys.path.insert(0, str(LAB))
from lab import LINKS, REROUTABLE, ROUTES  # noqa: E402  (mesma topologia do experimento)
sys.path.insert(0, str(LAB / 'agents'))
from json_final import BLOCO as BLOCO_JSON, ultimo_json  # noqa: E402  (mesmo extrator do multi.sh)

ULTIMA = {}  # última rodada lançada pelo painel (para mostrar a perda antes do runs.csv)
PHASES = ['Descoberta', 'Sintoma', 'Isolamento', 'Correção', 'Verificação', 'Relatório']
MODOS = {'llm', 'multi', 'static'}
ENLACES = ['r1-r2', 'r2-r4', 'h1-r1']  # cenários S1-S3 do experimento

# ---------------------------------------------------------------- topologia
IP_DONO = {}          # '10.0.12.2' -> 'r2'
VIZINHOS = {}         # frozenset({'r1','r2'}) -> 'r1-r2'
CONECTADAS = {}       # 'r1' -> [IPv4Network, ...]
for a, b, ipa, ipb in LINKS:
    for no, ip in ((a, ipa), (b, ipb)):
        itf = ipaddress.ip_interface(ip)
        IP_DONO[str(itf.ip)] = no
        CONECTADAS.setdefault(no, []).append(itf.network)
    VIZINHOS[frozenset((a, b))] = f'{a}-{b}'
H1, H2 = '10.0.1.10', '10.0.2.10'


def rotas_base():
    """{'r1': {'10.0.2.0/24': 'r2'}, ...}; 'default' vira 0.0.0.0/0."""
    tab = {}
    for no, rotas in ROUTES.items():
        tab[no] = {}
        for r in rotas:
            p = r.split()
            pref = '0.0.0.0/0' if p[0] == 'default' else p[0]
            tab[no][pref] = IP_DONO.get(p[2])
    return tab


def proximo_salto(tab, no, dst):
    ip = ipaddress.ip_address(dst)
    for net in CONECTADAS.get(no, []):
        if ip in net:
            return IP_DONO.get(dst) or None, True
    melhor = None
    for pref, nh in tab.get(no, {}).items():
        net = ipaddress.ip_network(pref, strict=False)
        if ip in net and (melhor is None or net.prefixlen > melhor[0].prefixlen):
            melhor = (net, nh)
    return (melhor[1] if melhor else None), False


def caminho(tab, origem, dst):
    """Lista de nós de origem até o dono de dst; termina em '?' se a rota some."""
    nos, atual = [origem], origem
    for _ in range(8):
        nh, direto = proximo_salto(tab, atual, dst)
        if nh is None:
            return nos + ['?']
        nos.append(nh)
        if direto:
            return nos
        atual = nh
    return nos + ['?']


# ---------------------------------------------------------------- análise de comandos
RE_MX = re.compile(r'(?:\./mx|\bmx|/mx)\s+(h[12]|r[1-4])\s+([^;&|\n]*)')
RE_ESCRITA = re.compile(r'^ip\s+(?:-\S+\s+)*(?:r|ro|rou|route)\s+(add|replace|change|del|delete)\s+(\S+)(.*)$')
RE_VIA = re.compile(r'\bvia\s+(\d+\.\d+\.\d+\.\d+)')
RE_IP = re.compile(r'\b(\d+\.\d+\.\d+\.\d+)\b')
RE_PERDA = re.compile(r'([\d.]+)% packet loss')


def chamadas_mx(cmd):
    return [(m.group(1), m.group(2).strip()) for m in RE_MX.finditer(cmd)]


def escritas(chamadas):
    out = []
    for no, c in chamadas:
        m = RE_ESCRITA.match(c)
        if m:
            via = RE_VIA.search(m.group(3))
            out.append({'no': no, 'verbo': m.group(1), 'prefixo': m.group(2),
                        'via': IP_DONO.get(via.group(1)) if via else None})
    return out


def pings(chamadas):
    out = []
    for no, c in chamadas:
        if c.startswith('ping'):
            ips = RE_IP.findall(c)
            if ips:
                out.append((no, ips[-1]))
    return out


def alvo_ping(no, ip):
    """'r1-r2' (enlace medido), 'e2e' (fim a fim) ou None."""
    if (no, ip) in (('h1', H2), ('h2', H1)):
        return 'e2e'
    dono = IP_DONO.get(ip)
    return VIZINHOS.get(frozenset((no, dono))) if dono else None


def classificar(chamadas, corrigido, fase_anterior, cmd=''):
    if escritas(chamadas):
        return 'Correção'
    if not chamadas and 'ping' in cmd:   # laço bloqueado (ex.: for p in ...; ./mx $1 ping $2)
        return 'Verificação' if corrigido else 'Isolamento'
    if corrigido:
        return 'Verificação'
    ps = pings(chamadas)
    if ps:
        return 'Sintoma' if all(alvo_ping(*p) == 'e2e' for p in ps) else 'Isolamento'
    if any(c.startswith(('traceroute', 'tracepath')) for _, c in chamadas):
        return 'Isolamento'
    return fase_anterior if fase_anterior and fase_anterior != 'Descoberta' else 'Descoberta'


# ---------------------------------------------------------------- leitura dos logs
def ler_csv(logs):
    linhas = {}
    p = logs / 'runs.csv'
    if p.exists():
        with open(p, newline='') as f:
            for r in csv.DictReader(f):
                linhas[r['id']] = r
    return linhas


def ler_audit(path):
    out = []
    if path.exists():
        for linha in path.read_text(errors='replace').splitlines():
            p = linha.split(' ', 3)
            if len(p) == 4:
                try:
                    out.append({'t': float(p[0]), 'veredito': p[1], 'no': p[2], 'cmd': p[3]})
                except ValueError:
                    pass
    return out


def iso(ts):
    try:
        return datetime.fromisoformat(ts.replace('Z', '+00:00')).timestamp()
    except (AttributeError, ValueError):
        return None


def meta_id(rid):
    m = re.match(r'^(llm|multi|static)_(\w+-\w+)_(\d+)_(\d+)$', rid)
    return (m.group(1), m.group(2), int(m.group(3)), int(m.group(4))) if m else None


class Estado:
    """Rotas e medições acumuladas; gera um retrato por passo para a topologia."""

    def __init__(self):
        self.tab = rotas_base()
        self.medidas = {}     # enlace -> perda medida (última)
        self.e2e = None

    def aplicar(self, esc):
        for e in esc:
            t = self.tab.setdefault(e['no'], {})
            pref = '0.0.0.0/0' if e['prefixo'] == 'default' else e['prefixo']
            if e['verbo'].startswith('del'):
                t.pop(pref, None)
            elif e['via']:
                t[pref] = e['via']

    def retrato(self):
        return {
            'ida': caminho(self.tab, 'h1', H2),
            'volta': caminho(self.tab, 'h2', H1),
            'medidas': dict(self.medidas),
            'e2e': self.e2e,
            'rotas': {n: dict(self.tab.get(n, {})) for n in ('r1', 'r4')},
        }


PAPEIS = ['diag', 'exec', 'valid']


def arquivos_agentes(logs, rid):
    """[(papel, ciclo, stem)] de uma rodada multiagente, em ordem de ciclo e de papel."""
    achados = []
    for p in logs.glob(f'{rid}.*.jsonl'):
        m = re.fullmatch(re.escape(rid) + r'\.(diag|exec|valid)(\d+)', p.stem)
        if m:
            achados.append((m.group(1), int(m.group(2)), p.stem))
    return sorted(achados, key=lambda a: (a[1], PAPEIS.index(a[0])))


def arquivos_rodada(logs, rid):
    return [p for p in logs.glob(f'{rid}*') if p.name.split('.')[0] == rid and p.suffix in ('.jsonl', '.audit', '.txt')]


def montar_rodada(logs, rid, csvs):
    meta = meta_id(rid)
    if not meta:
        return None
    modo, enlace, rep, t_id = meta
    linha = csvs.get(rid)
    t0 = float(linha['t_inj']) if linha else float(t_id)
    audit = ler_audit(logs / f'{rid}.audit')
    passos, info = [], {'custo': None, 'turnos': None, 'concluida': bool(linha)}
    estado = Estado()
    fase = None
    corrigido = False

    def acao(t, cmd, desc, saida, erro, bloqueio, mx):
        nonlocal fase, corrigido
        ch = chamadas_mx(cmd)
        fase = classificar(ch, corrigido, fase, cmd)
        # sem registro no audit (ex.: llm_r2-r4_2, audit truncado) -> usa o texto do comando
        sem_audit = not bloqueio and not mx and bool(ch) and saida is not None
        executou = not bloqueio and (any(m['veredito'] == 'ALLOW' for m in mx) or sem_audit)
        if executou:
            feitos = ch if sem_audit else [(m['no'], m['cmd']) for m in mx if m['veredito'] == 'ALLOW']
            esc = escritas(feitos)
            estado.aplicar(esc)
            if esc:
                corrigido = True
            ps = pings(ch)
            perdas = [float(x) for x in RE_PERDA.findall(saida or '')]
            if ps and len(ps) == len(perdas):
                for (no, ip), perda in zip(ps, perdas):
                    alvo = alvo_ping(no, ip)
                    if alvo == 'e2e':
                        estado.e2e = perda
                    elif alvo:
                        estado.medidas[alvo] = perda
        passos.append({
            'tipo': 'acao', 't': t, 'fase': fase, 'cmd': cmd, 'desc': desc,
            'saida': saida, 'erro': erro, 'bloqueio': bloqueio, 'mx': mx, 'sem_audit': sem_audit,
            'nos': sorted({n for n, _ in ch}), 'estado': estado.retrato(),
        })

    def ler_agente(p, audit, t_ult):
        """Converte o stream-json de um agente em passos; devolve (t da última ação, evento result ou None)."""
        pend, fim = {}, None   # tool_use_id -> dados da ação
        linhas = p.read_text(errors='replace').splitlines() if p.exists() else []
        for raw in linhas:
            try:
                d = json.loads(raw)
            except ValueError:
                continue          # linha ainda sendo escrita
            tp = d.get('type')
            if tp == 'assistant':
                for b in d.get('message', {}).get('content', []):
                    if b.get('type') == 'thinking' and b.get('thinking', '').strip():
                        passos.append({'tipo': 'pensamento', 't': t_ult, 'texto': b['thinking'].strip(),
                                       'fonte': 'raciocínio'})
                    elif b.get('type') == 'text' and b.get('text', '').strip():
                        passos.append({'tipo': 'pensamento', 't': t_ult, 'texto': b['text'].strip(),
                                       'fonte': 'mensagem'})
                    elif b.get('type') == 'tool_use':
                        inp = b.get('input', {})
                        pend[b['id']] = {'cmd': inp.get('command', json.dumps(inp)),
                                         'desc': inp.get('description', ''), 'bloqueio': None,
                                         'ferramenta': b.get('name')}
            elif tp == 'system' and d.get('subtype') == 'permission_denied':
                if d.get('tool_use_id') in pend:
                    pend[d['tool_use_id']]['bloqueio'] = d.get('decision_reason') or d.get('message')
            elif tp == 'user':
                ts = iso(d.get('timestamp')) or t_ult
                for b in d.get('message', {}).get('content', []):
                    if not isinstance(b, dict) or b.get('type') != 'tool_result':
                        continue
                    a = pend.pop(b.get('tool_use_id'), None)
                    if not a:
                        continue
                    cont = b.get('content')
                    if isinstance(cont, list):
                        cont = '\n'.join(x.get('text', '') for x in cont if isinstance(x, dict))
                    mx = [m for m in audit if t_ult < m['t'] <= ts + 0.5]
                    inicio = mx[0]['t'] if mx else t_ult
                    acao(inicio, a['cmd'], a['desc'], cont or '', bool(b.get('is_error')),
                         a['bloqueio'], mx)
                    t_ult = ts
            elif tp == 'result':
                fim = d
        for a in pend.values():   # ação ainda executando (ao vivo)
            mx = [m for m in audit if m['t'] > t_ult]
            acao(mx[0]['t'] if mx else t_ult, a['cmd'], a['desc'], None, False, a['bloqueio'], mx)
            passos[-1]['executando'] = True
        return t_ult, fim

    def marcar_relatorio(inicio=0, fase_final=True):
        """Texto final depois da última ação = relatório do agente (sem o bloco JSON, mostrado na passagem)."""
        for s in reversed(passos[inicio:]):
            if s['tipo'] == 'acao':
                break
            if s['tipo'] == 'pensamento':
                s['tipo'] = 'relatorio'
                s['texto'] = BLOCO_JSON.sub('', s['texto']).strip() or 'Resultado entregue em JSON (abaixo).'
                if fase_final:
                    s['fase'] = 'Relatório'
                break

    equipe = None
    if modo == 'llm':
        _, fim = ler_agente(logs / f'{rid}.jsonl', audit, t0)
        if fim:
            info.update(custo=fim.get('total_cost_usd'), turnos=fim.get('num_turns'), fim_agente=True)
            marcar_relatorio()
    elif modo == 'multi':
        ag = arquivos_agentes(logs, rid)
        equipe = {p: {'papel': p, 'ciclo': None, 'status': 'aguardando', 'chamadas': 0, 'negadas': 0}
                  for p in PAPEIS}
        t_ult, custo, turnos, fim, audit = t0, 0.0, 0, None, []
        for i, (papel, k, stem) in enumerate(ag):
            aud = ler_audit(logs / f'{stem}.audit')
            audit += aud
            inicio = len(passos)
            passos.append({'tipo': 'agente', 't': t_ult, 'papel': papel, 'ciclo': k})
            t_ult, fim = ler_agente(logs / f'{stem}.jsonl', aud, t_ult)
            dados = ultimo_json(fim.get('result')) if fim else None
            e = equipe[papel]
            e['ciclo'] = k
            e['chamadas'] += len(aud)
            e['negadas'] += sum(m['veredito'] == 'DENY' for m in aud)
            if fim:
                marcar_relatorio(inicio, fase_final=papel == 'valid')
                custo += fim.get('total_cost_usd') or 0
                turnos += fim.get('num_turns') or 0
                e['status'] = ('aprovado' if dados.get('ok') is True else 'reprovado') \
                    if papel == 'valid' and isinstance(dados, dict) else 'concluido'
                passos.append({'tipo': 'passagem', 't': t_ult, 'dados': dados})
            elif linha or i < len(ag) - 1:
                e['status'] = 'falhou'
                passos.append({'tipo': 'passagem', 't': t_ult, 'dados': None})
            else:
                e['status'] = 'trabalhando'
            for s in passos[inicio:]:
                s.update(papel=papel, ciclo=k)
            if papel == 'valid':   # executor sem arquivo neste ciclo: não foi acionado (escalada)
                if not any(p == 'exec' and c == k for p, c, _ in ag):
                    equipe['exec'].update(ciclo=k, status='nao_acionado')
        if ag and fim and ag[-1][0] == 'valid':
            info['fim_agente'] = True
        info.update(custo=custo if ag else None, turnos=turnos if ag else None,
                    ciclos=max((k for _, k, _ in ag), default=0))
        equipe = list(equipe.values())
    else:
        txt = logs / f'{rid}.txt'
        saida = txt.read_text(errors='replace') if txt.exists() else ''
        for i, m in enumerate(audit):
            s = saida if i == 0 else ''
            if i == 0 and 'perda fim-a-fim' in saida:
                s = re.sub(r'perda fim-a-fim: ([\d.]+)%', r'\1% packet loss', saida.splitlines()[0])
            acao(m['t'], f"./mx {m['no']} {m['cmd']}", 'passo fixo do script', s, False, None, [m])
        if saida:
            passos.append({'tipo': 'relatorio', 't': audit[-1]['t'] if audit else t0, 'fase': 'Relatório',
                           'texto': '```\n' + saida.strip() + '\n```', 'fonte': 'saída do script'})

    t_fim = float(linha['t_fim']) if linha else None
    viva = not linha and (time.time() - max(
        [p.stat().st_mtime for p in arquivos_rodada(logs, rid)] or [0])) < 180
    return {
        'id': rid, 'modo': modo, 'enlace': enlace, 'repeticao': rep,
        'perda': linha['perda'] if linha else (ULTIMA.get('perda') if ULTIMA.get('modo') == modo and
                  ULTIMA.get('enlace') == enlace and abs(ULTIMA.get('t', 0) - t_id) < 30 else None),
        'contornavel': enlace in REROUTABLE,
        't0': t0, 't_fim': t_fim, 'agora': time.time(),
        'sucesso': (linha['sucesso'] == '1') if linha else None,
        'viva': viva, **info,
        'chamadas_mx': len(audit),
        'negadas_mx': sum(m['veredito'] == 'DENY' for m in audit),
        'bloqueios_cc': sum(1 for s in passos if s['tipo'] == 'acao' and s.get('bloqueio')),
        'passos': passos, 'fases': PHASES, 'equipe': equipe,
        'base': Estado().retrato(),
    }


def listar(logs):
    csvs = ler_csv(logs)
    # stems de agentes (<id>.diag1, ...) contam como a rodada <id>
    ids = {p.name.split('.')[0] for p in logs.glob('*.jsonl')} | {p.stem for p in logs.glob('*.txt')} | set(csvs)
    out = []
    for rid in ids:
        meta = meta_id(rid)
        if not meta:
            continue
        linha = csvs.get(rid)
        mt = max([a.stat().st_mtime for a in arquivos_rodada(logs, rid)] or [0])
        out.append({'id': rid, 'modo': meta[0], 'enlace': meta[1], 'repeticao': meta[2], 't': meta[3],
                    'sucesso': (linha['sucesso'] == '1') if linha else None,
                    'viva': not linha and time.time() - mt < 180})
    out.sort(key=lambda r: -r['t'])
    return out


# ---------------------------------------------------------------- servidor
class Painel(BaseHTTPRequestHandler):
    logs: Path = LAB / 'logs'
    proc = None

    def log_message(self, *a):
        pass

    def _json(self, obj, code=200):
        body = json.dumps(obj, ensure_ascii=False).encode()
        self.send_response(code)
        self.send_header('Content-Type', 'application/json; charset=utf-8')
        self.send_header('Cache-Control', 'no-store')
        self.send_header('Content-Length', str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        u = urlparse(self.path)
        q = parse_qs(u.query)
        if u.path in ('/', '/index.html'):
            body = (AQUI / 'index.html').read_bytes()
            self.send_response(200)
            self.send_header('Content-Type', 'text/html; charset=utf-8')
            self.send_header('Content-Length', str(len(body)))
            self.end_headers()
            self.wfile.write(body)
        elif u.path == '/api/runs':
            self._json(listar(self.logs))
        elif u.path == '/api/run':
            rid = q.get('id', [''])[0]
            r = montar_rodada(self.logs, rid, ler_csv(self.logs)) if meta_id(rid) else None
            self._json(r if r else {'erro': 'rodada não encontrada'}, 200 if r else 404)
        elif u.path == '/api/status':
            mn = subprocess.run(['pgrep', '-f', 'mininet:h1$'], capture_output=True).returncode == 0
            ativo = Painel.proc is not None and Painel.proc.poll() is None
            self._json({'mininet': mn, 'rodando': ativo, 'enlaces': ENLACES, 'contornaveis': sorted(REROUTABLE)})
        else:
            self._json({'erro': 'não encontrado'}, 404)

    def do_POST(self):
        if urlparse(self.path).path != '/api/start':
            return self._json({'erro': 'não encontrado'}, 404)
        try:
            n = int(self.headers.get('Content-Length', 0))
            d = json.loads(self.rfile.read(n) or b'{}')
            modo, enlace, perda = d.get('modo'), d.get('enlace'), int(d.get('perda', 30))
        except (ValueError, TypeError):
            return self._json({'erro': 'pedido inválido'}, 400)
        if modo not in MODOS or enlace not in ENLACES or not 1 <= perda <= 100:
            return self._json({'erro': 'modo, enlace ou perda inválidos'}, 400)
        if Painel.proc is not None and Painel.proc.poll() is None:
            return self._json({'erro': 'já existe uma rodada em execução'}, 409)
        if subprocess.run(['pgrep', '-f', 'mininet:h1$'], capture_output=True).returncode != 0:
            return self._json({'erro': 'Mininet não está rodando: abra outro terminal e rode '
                                       '"sudo python3 lab/lab.py start"'}, 409)
        ULTIMA.update(modo=modo, enlace=enlace, perda=str(perda), t=time.time())
        saida = open(self.logs / 'painel_ultima_rodada.log', 'w')
        Painel.proc = subprocess.Popen(['bash', str(LAB / 'run.sh'), modo, enlace, '1', str(perda)],
                                       cwd=LAB, stdout=saida, stderr=subprocess.STDOUT,
                                       start_new_session=True)
        self._json({'ok': True})


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--porta', type=int, default=8080)
    ap.add_argument('--logs', type=Path, default=LAB / 'logs')
    a = ap.parse_args()
    Painel.logs = a.logs.resolve()
    srv = ThreadingHTTPServer(('127.0.0.1', a.porta), Painel)
    print(f'Painel em http://localhost:{a.porta}  (logs: {Painel.logs})  Ctrl-C encerra', flush=True)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == '__main__':
    main()
