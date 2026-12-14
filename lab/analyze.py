#!/usr/bin/env python3
"""Lê logs/ e gera ../relatorio/resultados.tex (tabelas + macros) e ../relatorio/trace.txt.

  python3 lab/analyze.py [id_da_rodada_do_trace]

A comparação do T2 usa só o lote de 13/12/2026 (LOTE_DESDE): equipe, agente único e script rodados no
mesmo dia, com o mesmo mx e o mesmo Claude Code. O lote do T1 (out/2026) e os ensaios continuam em logs/,
fora da tabela. Rodadas em que o agente não chegou a trabalhar porque a conta do Claude Code atingiu o
limite de uso (evento rate_limit_event "rejected" no .jsonl) são descartadas e contadas à parte.
"""
import csv
import json
import pathlib
import re
import statistics as st
import sys
import textwrap

HERE = pathlib.Path(__file__).parent
LOGS, OUT = HERE / 'logs', HERE.parent / 'relatorio'
sys.path.insert(0, str(HERE / 'agents'))
import json_final  # noqa: E402

LOTE_DESDE = 1797186500.0  # 13/12/2026 15:28 (BRT), primeira rodada do lote do T2; antes: lote do T1 e ensaios
TRACE_PADRAO = 'multi_r1-r2_9_1797189805'  # rodada de S1 do log de raciocínio no relatório (TTR perto da mediana)


def events(rid):
    p = LOGS / f'{rid}.jsonl'
    return [json.loads(l) for l in p.read_text(encoding='utf-8').splitlines() if l.strip()] if p.exists() else []


PAPEIS = {'diag': 'Diagnosticador', 'exec': 'Executor', 'valid': 'Validador'}
ROTULO = {'multi': 'Multiagente', 'llm': 'Agente único', 'static': 'Script estático'}
CENARIO = {'r1-r2': 'S1', 'r2-r4': 'S2', 'h1-r1': 'S3'}


def arquivos_multi(rid):
    """[(papel, ciclo, stem)] de uma rodada multiagente, em ordem de ciclo e de papel."""
    achados = []
    for p in LOGS.glob(f'{rid}.*.jsonl'):
        m = re.fullmatch(re.escape(rid) + r'\.(diag|exec|valid)(\d+)', p.stem)
        if m:
            achados.append((m.group(1), int(m.group(2)), p.stem))
    return sorted(achados, key=lambda a: (a[1], list(PAPEIS).index(a[0])))


def stems(r):
    """Arquivos de log de uma rodada: um por agente no modo multi, o próprio id nos demais."""
    return [s for *_, s in arquivos_multi(r['id'])] if r['modo'] == 'multi' else [r['id']]


def resultado(stem):
    return next((e for e in events(stem) if e.get('type') == 'result'), {})


def limite_de_uso(stem):
    """O Claude Code recusou a sessão por limite de uso da conta (o agente não trabalhou de fato)."""
    return any(e.get('type') == 'rate_limit_event' and (e.get('rate_limit_info') or {}).get('status') == 'rejected'
               for e in events(stem))


def bloqueados(stem):
    """Comandos barrados pelo próprio Claude Code (camada 2), antes de chegar ao mx."""
    return sum(e.get('type') == 'system' and e.get('subtype') == 'permission_denied' for e in events(stem))


MX = re.compile(r'(?:\./mx|/mx)\s+(?:h[12]|r[1-4])\s')


def mx_jsonl(rid):
    """Chamadas ao mx nos comandos do agente que chegaram a executar (não bloqueados pelo Claude Code)."""
    usos, bloq = {}, set()
    for e in events(rid):
        for b in blocks(e):
            if b['type'] == 'tool_use':
                usos[b['id']] = b['input'].get('command', '')
        if e.get('type') == 'system' and e.get('subtype') == 'permission_denied':
            bloq.add(e.get('tool_use_id'))
    return sum(len(MX.findall(c)) for i, c in usos.items() if i not in bloq)


def calls(rid):
    p = LOGS / f'{rid}.audit'
    lines = p.read_text(encoding='utf-8').splitlines() if p.exists() else []
    # O audit é a fonte principal. Em llm_r2-r4_2 (T1) ele foi truncado (faltam os 7 últimos registros);
    # nas demais rodadas LLM a contagem pelo .jsonl é idêntica à do audit, então usamos o maior valor.
    return max(len(lines), mx_jsonl(rid)), sum(' DENY ' in l for l in lines)


def blocks(e):
    m = e.get('message')
    c = m.get('content') if isinstance(m, dict) else None
    return [b for b in c if isinstance(b, dict)] if isinstance(c, list) else []


LOSS = re.compile(r'([\d.]+)% packet loss')
LINK = re.compile(r'^\s*([hr]\d)\s*-+>?\s*([hr]\d)\b')
PING = re.compile(r'\./mx\s+(h[12]|r[1-4])\s+ping\b[^;|&]*?\b(10\.0\.\d+)\.\d+')
SUBREDE = {'10.0.1': ('h1', 'r1'), '10.0.12': ('r1', 'r2'), '10.0.13': ('r1', 'r3'),
           '10.0.24': ('r2', 'r4'), '10.0.34': ('r3', 'r4'), '10.0.2': ('r4', 'h2')}


def rotulo_ping(origem, rede):
    """Enlace medido por um ping: o par de vizinhos da sub-rede, ou origem->h2 quando é fim a fim."""
    par = SUBREDE.get(rede)
    return f'{par[0]}-{par[1]}' if par and origem in par else f'{origem}->{"h2" if rede == "10.0.2" else rede}'


def observacao(c, cmd=''):
    """Resumo de uma saída: perdas rotuladas por enlace (laço com rótulos ou vários pings), ou a linha de perda."""
    ls = c.strip().splitlines()
    pares, rot = [], None
    for l in ls:
        m = LINK.match(l)
        if m:
            rot = f'{m.group(1)}-{m.group(2)}'
        p = LOSS.search(l)
        if p and rot:
            pares.append(f'{rot} {float(p.group(1)):.0f}%')
            rot = None
    perdas = [float(p.group(1)) for p in map(LOSS.search, ls) if p]
    pings = PING.findall(cmd)
    if len(pares) < 2 and len(pings) > 1 and len(pings) == len(perdas):
        pares = [f'{rotulo_ping(o, r)} {x:.0f}%' for (o, r), x in zip(pings, perdas)]
    if len(pares) > 1:
        return 'perda por enlace: ' + ', '.join(pares)
    perda = next((l for l in ls if 'packet loss' in l), None)
    return re.sub(r', time \d+ms', '', perda.strip()) if perda else None


CD = re.compile(r'^cd \S+\s*(?:;|&&)\s*')
ESCRITA = re.compile(r'\bip\s+(?:-\S+\s+)*r\w*\s+(?:add|replace|change|del)')


def trace(rid, width=88, limite=14, pensamentos=True, relatorio=True):
    """Trecho do raciocínio para o relatório: pensamentos, ações executadas e observações úteis.
    Omite chamadas bloqueadas pelo Claude Code, observações sem medição (ex.: listagem de endereços)
    e pensamentos curtos (até 6 palavras) que só anunciam a próxima ação (ex.: "Vou começar mapeando...").
    pensamentos=False deixa só ações e observações; relatorio=False omite o texto final do agente.
    Cada observação vem logo abaixo da ação que a produziu. Se passar do limite, saem primeiro as
    ações de leitura sem observação (ex.: ip addr); a numeração das ações mostra o que foi omitido."""
    evs, bloq, saida = events(rid), set(), {}
    for e in evs:
        if e.get('type') == 'system' and e.get('subtype') == 'permission_denied':
            bloq.add(e.get('tool_use_id'))
        for b in blocks(e):
            if b['type'] == 'tool_result':
                c = b.get('content')
                saida[b.get('tool_use_id')] = c if isinstance(c, str) else ' '.join(x.get('text', '') for x in c or [])
    itens, n = [], 0  # (texto, descartável)
    for e in evs:
        for b in blocks(e):
            if e['type'] == 'assistant' and b['type'] in ('text', 'thinking'):
                t = b.get('text') or b.get('thinking') or ''
                t = ' '.join(l for l in t.splitlines() if not l.lstrip().startswith('#'))  # sem títulos markdown
                t = ' '.join(t.replace('**', '').split())
                if len(t.split()) > 6:
                    itens.append(('Pensamento: ' + t, not pensamentos))
            elif b['type'] == 'tool_use' and b['id'] not in bloq:
                n += 1
                cmd = CD.sub('', b['input'].get('command', b['name']))
                obs = observacao(saida.get(b['id'], ''), cmd)
                itens.append((f'Ação {n}: {cmd}', not obs and not ESCRITA.search(cmd)))
                if obs:
                    itens.append(('  Obs: ' + obs, False))
    if itens and itens[-1][0].startswith('Pensamento:'):  # texto final do agente = relatório ao operador
        itens[-1] = ('Relatório:' + itens[-1][0][len('Pensamento:'):], False)
        if not relatorio:
            itens.pop()
    itens = [x for x in itens if pensamentos or not x[0].startswith('Pensamento:')]
    while len(itens) > limite and any(d for _, d in itens):  # tira ações de leitura sem observação
        itens.remove(next(x for x in itens if x[1]))       # (a numeração das ações fica com o buraco)
    out = [t for t, _ in itens]
    if len(out) > limite:
        out = out[:limite - 1] + ['[...]'] + out[-1:]
    return '\n'.join(linha(l, width) for l in out)


def linha(l, width):
    """Uma linha do trace: ASCII/latin-1, encurtada a `width` colunas, mantendo o recuo inicial."""
    ascii_ = str.maketrans({'↔': '<->', '→': '->', '←': '<-', '—': '--', '–': '-', '…': '...',
                            '“': '"', '”': '"', '‘': "'", '’': "'"})
    recuo = l[:len(l) - len(l.lstrip())]
    return recuo + (textwrap.shorten(l.translate(ascii_), width - len(recuo), placeholder=' ...')
                    .encode('latin-1', 'replace').decode('latin-1'))


def entrega(papel, stem):
    """Mensagem estruturada que o agente passou adiante (bloco JSON final), resumida em uma ou duas linhas."""
    d = json_final.ultimo_json(json_final.ler_resultado(LOGS / f'{stem}.jsonl'))
    if not isinstance(d, dict):
        return ['Entrega (JSON): nenhuma']
    if papel == 'diag':
        ls = [f"Entrega (JSON): acao={d.get('acao')}, enlace={d.get('enlace')}, perda_medida={d.get('perda_medida')}"]
        mud = '; '.join(json_final.plano(d))
        return ls + ([f'  mudancas: {mud}'] if mud else ['  mudancas: [] (nada a alterar)'])
    if papel == 'exec':
        nos = ', '.join(a.get('no', '?') for a in d.get('aplicadas') or [])
        return [f"Entrega (JSON): aplicadas=[{nos}], erros={len(d.get('erros') or [])}"]
    return [f"Entrega (JSON): ok={json.dumps(d.get('ok'))}, perda_fim_a_fim={d.get('perda_fim_a_fim')}, "
            f"rotas_alteradas={len(d.get('rotas_alteradas') or [])}"]


LIMITE_PAPEL = {'diag': 9, 'exec': 2, 'valid': 3}  # linhas por papel, sem contar o cabeçalho e a entrega


def trace_multi(rid, width=88):
    """Raciocínio dos três agentes de uma rodada, um bloco por agente e ciclo, cada um com sua entrega
    (o bloco JSON final substitui o texto final do agente; executor e validador sem pensamentos)."""
    blocos = []
    for papel, k, stem in arquivos_multi(rid):
        cab = f'[{PAPEIS[papel]}]' + (f' ciclo {k}' if k > 1 else '')
        blocos.append('\n'.join([cab, trace(stem, width, LIMITE_PAPEL[papel], papel == 'diag', False)] +
                                [linha(l, width) for l in entrega(papel, stem)]))
    return '\n'.join(blocos)


def br(x, d=1):
    """Número com vírgula decimal (português)."""
    return f'{x:.{d}f}'.replace('.', ',')


def main(trace_id=None):
    todas = list(csv.DictReader(open(LOGS / 'runs.csv', encoding='utf-8')))
    lote = [r for r in todas if float(r['t_inj']) >= LOTE_DESDE]
    sem_agente = {r['id'] for r in lote if r['modo'] != 'static' and any(limite_de_uso(s) for s in stems(r))}
    runs = [r for r in lote if r['id'] not in sem_agente]
    groups = {}
    for r in runs:
        groups.setdefault((r['modo'], r['enlace']), []).append(r)
    descartes = {}
    for r in lote:
        if r['id'] in sem_agente:
            descartes[(r['modo'], r['enlace'])] = descartes.get((r['modo'], r['enlace']), 0) + 1

    rows, cost, turns, model = [], {}, {}, '?'  # custo e turnos por modo (llm, multi)
    papel = {}  # (papel, enlace) -> {'t': [], 'c': [], 'n': [], 'u': []}
    ciclos, bloq, negadas = [], {}, 0
    for mode in ROTULO:
        grupo = []
        for link in CENARIO:
            rs = groups.get((mode, link), [])
            cel = f'{CENARIO[link]} ({link})'
            if not rs:
                if descartes.get((mode, link)):
                    grupo.append(f' & {cel} & 0 & \\multicolumn{{5}}{{c}}{{\\emph{{interrompido pelo limite de uso}}}} \\\\')
                continue
            ttr = [float(r['t_fim']) - float(r['t_inj']) for r in rs]
            c = [tuple(map(sum, zip(*[calls(s) for s in stems(r)]))) or (0, 0) for r in rs]
            negadas += sum(d for _, d in c)
            succ = sum(r['sucesso'] == '1' for r in rs)
            custos = []
            for r in rs:
                fins = [resultado(s) for s in stems(r)]
                if any(fins):
                    custos.append(sum(f.get('total_cost_usd') or 0 for f in fins))
                    cost.setdefault(mode, []).append(custos[-1])
                    turns.setdefault(mode, []).append(sum(f.get('num_turns') or 0 for f in fins))
                for s in stems(r):
                    bloq[mode] = bloq.get(mode, 0) + bloqueados(s)
                    model = next((e['model'] for e in events(s) if e.get('type') == 'system' and e.get('model')), model)
                if mode == 'multi':
                    ag = arquivos_multi(r['id'])
                    ciclos.append(max((k for _, k, _ in ag), default=0))
                    for p in PAPEIS:
                        meus = [s for pp, _, s in ag if pp == p]
                        if meus:
                            d = papel.setdefault((p, link), {'t': [], 'c': [], 'n': [], 'u': []})
                            d['t'].append(sum((resultado(s).get('duration_ms') or 0) / 1000 for s in meus))
                            d['c'].append(sum(calls(s)[0] for s in meus))
                            d['n'].append(sum(resultado(s).get('num_turns') or 0 for s in meus))
                            d['u'].append(sum(resultado(s).get('total_cost_usd') or 0 for s in meus))
            grupo.append(f" & {cel} & {len(rs)} & {100 * succ / len(rs):.0f}\\% & "
                         f"{br(st.mean(ttr))} $\\pm$ {br(st.pstdev(ttr))} & {br(st.mean(x for x, _ in c))} & "
                         f"{sum(d for _, d in c)} & {br(st.mean(custos), 2) if custos else '--'} \\\\")
        if grupo:
            grupo[0] = ROTULO[mode] + grupo[0]
            rows.append('\n'.join(grupo))

    fmt = lambda xs: br(st.mean(xs), 2) if xs else '?'
    linhas_papeis = [f"{PAPEIS[p]} & {CENARIO[l]} & {br(st.mean(d['t']))} & {br(st.mean(d['c']))} & "
                     f"{br(st.mean(d['n']))} & {br(st.mean(d['u']), 2)} \\\\"
                     for p in PAPEIS for l in CENARIO for d in [papel.get((p, l))] if d]
    nl = sum(r['modo'] == 'llm' for r in lote if r['id'] in sem_agente)
    nm = sum(r['modo'] == 'multi' for r in lote if r['id'] in sem_agente)
    (OUT / 'resultados.tex').write_text(
        f"\\newcommand{{\\modeloLLM}}{{\\texttt{{{model.replace('_', chr(92) + '_')}}}}}\n"
        f"\\newcommand{{\\custoMedio}}{{{fmt(cost.get('llm'))}}}\n"
        f"\\newcommand{{\\turnosMedios}}{{{fmt(turns.get('llm'))}}}\n"
        f"\\newcommand{{\\custoMulti}}{{{fmt(cost.get('multi'))}}}\n"
        f"\\newcommand{{\\turnosMulti}}{{{fmt(turns.get('multi'))}}}\n"
        f"\\newcommand{{\\ciclosMedios}}{{{br(st.mean(ciclos)) if ciclos else '?'}}}\n"
        f"\\newcommand{{\\nRodadas}}{{{len(runs)}}}\n"
        f"\\newcommand{{\\nLimiteLLM}}{{{nl}}}\n"
        f"\\newcommand{{\\nLimiteMulti}}{{{nm}}}\n"
        f"\\newcommand{{\\negadasMx}}{{{negadas}}}\n"
        f"\\newcommand{{\\bloqueiosLLM}}{{{bloq.get('llm', 0)}}}\n"
        f"\\newcommand{{\\bloqueiosMulti}}{{{bloq.get('multi', 0)}}}\n"
        f"\\newcommand{{\\linhasResultados}}{{\n" + '\n\\midrule\n'.join(rows) + "\n}\n"
        f"\\newcommand{{\\linhasPapeis}}{{" + ''.join('\n' + l for l in linhas_papeis) + "\n}\n",
        encoding='utf-8')

    modo = 'multi' if any(r['modo'] == 'multi' for r in runs) else 'llm'
    ok = [r for r in runs if r['modo'] == modo and r['sucesso'] == '1']
    if not trace_id and TRACE_PADRAO in {r['id'] for r in ok}:
        trace_id = TRACE_PADRAO
    if not trace_id:  # rodada típica de S1: a de TTR mediano
        s1 = sorted((r for r in ok if r['enlace'] == 'r1-r2'), key=lambda r: float(r['t_fim']) - float(r['t_inj']))
        trace_id = (s1[(len(s1) - 1) // 2] if s1 else ok[0])['id'] if ok else None
    if trace_id:
        (OUT / 'trace.txt').write_text((trace_multi(trace_id) if trace_id.startswith('multi') else trace(trace_id))
                                       + '\n', encoding='utf-8')
    print('\n'.join(rows), f'\nmodelo={model} custo={ {m: fmt(c) for m, c in cost.items()} } '
          f'turnos={ {m: fmt(t) for m, t in turns.items()} } trace={trace_id}\n'
          f'lote: {len(runs)} rodadas válidas; descartadas por limite de uso: {sorted(sem_agente)}\n'
          f'bloqueios do Claude Code: {bloq}; negadas pelo mx: {negadas}')
    print('\n'.join(linhas_papeis))


if __name__ == '__main__':
    main(*sys.argv[1:2])
