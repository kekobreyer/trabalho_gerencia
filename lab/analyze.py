#!/usr/bin/env python3
"""Lê logs/ e gera ../relatorio/resultados.tex (tabela + macros) e ../relatorio/trace.txt."""
import csv
import json
import pathlib
import re
import statistics as st
import textwrap

HERE = pathlib.Path(__file__).parent
LOGS, OUT = HERE / 'logs', HERE.parent / 'relatorio'


def events(rid):
    p = LOGS / f'{rid}.jsonl'
    return [json.loads(l) for l in p.read_text(encoding='utf-8').splitlines() if l.strip()] if p.exists() else []


PAPEIS = {'diag': 'Diagnosticador', 'exec': 'Executor', 'valid': 'Validador'}
ROTULO = {'llm': 'Agente LLM', 'multi': 'Multiagente', 'static': 'Script estático'}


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


MX = re.compile(r'(?:\./mx|/mx)\s+(?:h[12]|r[1-4])\s')


def mx_jsonl(rid):
    """Chamadas ao mx nos comandos do agente que chegaram a executar (não bloqueados pelo Claude Code)."""
    usos, bloqueados = {}, set()
    for e in events(rid):
        for b in blocks(e):
            if b['type'] == 'tool_use':
                usos[b['id']] = b['input'].get('command', '')
        if e.get('type') == 'system' and e.get('subtype') == 'permission_denied':
            bloqueados.add(e.get('tool_use_id'))
    return sum(len(MX.findall(c)) for i, c in usos.items() if i not in bloqueados)


def calls(rid):
    p = LOGS / f'{rid}.audit'
    lines = p.read_text(encoding='utf-8').splitlines() if p.exists() else []
    # O audit é a fonte principal. Em llm_r2-r4_2 ele foi truncado (faltam os 7 últimos registros);
    # nas demais 29 rodadas LLM a contagem pelo .jsonl é idêntica à do audit, então usamos o maior valor.
    return max(len(lines), mx_jsonl(rid)), sum(' DENY ' in l for l in lines)


def blocks(e):
    m = e.get('message')
    c = m.get('content') if isinstance(m, dict) else None
    return [b for b in c if isinstance(b, dict)] if isinstance(c, list) else []


LOSS = re.compile(r'([\d.]+)% packet loss')
LINK = re.compile(r'^\s*([hr]\d)\s*-+>?\s*([hr]\d)\b')


def observacao(c):
    """Resumo de uma saída: perdas rotuladas por enlace (laço de medição), ou a linha de perda."""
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
    if len(pares) > 1:
        return 'perda por enlace: ' + ', '.join(pares)
    perda = next((l for l in ls if 'packet loss' in l), None)
    return re.sub(r', time \d+ms', '', perda.strip()) if perda else None


def trace(rid, width=92, limite=14):
    """Trecho do raciocínio para o relatório: pensamentos, ações executadas e observações úteis.
    Omite chamadas bloqueadas pelo Claude Code, observações sem medição (ex.: listagem de endereços)
    e pensamentos curtos (até 6 palavras) que só anunciam a próxima ação (ex.: "Vou começar mapeando...")."""
    out, n, cmds, bloq = [], 0, {}, set()
    evs = events(rid)
    for e in evs:
        if e.get('type') == 'system' and e.get('subtype') == 'permission_denied':
            bloq.add(e.get('tool_use_id'))
    for e in evs:
        for b in blocks(e):
            if e['type'] == 'assistant' and b['type'] in ('text', 'thinking'):
                t = b.get('text') or b.get('thinking') or ''
                t = ' '.join(l for l in t.splitlines() if not l.lstrip().startswith('#'))  # sem títulos markdown
                t = ' '.join(t.replace('**', '').split())
                if len(t.split()) > 6:
                    out.append('Pensamento: ' + t)
            elif b['type'] == 'tool_use' and b['id'] not in bloq:
                n += 1
                out.append(f"Ação {n}: {b['input'].get('command', b['name'])}")
            elif b['type'] == 'tool_result' and b.get('tool_use_id') not in bloq:
                c = b.get('content')
                c = c if isinstance(c, str) else ' '.join(x.get('text', '') for x in c or [])
                obs = observacao(c)
                if obs:
                    out.append('  Obs: ' + obs)
    if out and out[-1].startswith('Pensamento:'):   # texto final do agente = relatório ao operador
        out[-1] = 'Relatório:' + out[-1][len('Pensamento:'):]
    if len(out) > limite:
        out = out[:limite - 1] + ['[...]'] + out[-1:]
    ascii_ = str.maketrans({'↔': '<->', '→': '->', '←': '<-', '—': '--', '–': '-', '…': '...',
                            '“': '"', '”': '"', '‘': "'", '’': "'"})
    return '\n'.join(textwrap.shorten(l.translate(ascii_), width, placeholder=' ...')
                     .encode('latin-1', 'replace').decode('latin-1') for l in out)


def trace_multi(rid):
    """Raciocínio dos três agentes de uma rodada, um bloco por agente e ciclo."""
    blocos = []
    for papel, k, stem in arquivos_multi(rid):
        blocos.append(f'[{PAPEIS[papel]}]' + (f' ciclo {k}' if k > 1 else '') + '\n' + trace(stem, limite=8))
    return '\n'.join(blocos)


def br(x, d=1):
    """Número com vírgula decimal (português)."""
    return f'{x:.{d}f}'.replace('.', ',')


def main():
    runs = list(csv.DictReader(open(LOGS / 'runs.csv', encoding='utf-8')))
    groups = {}
    for r in runs:
        groups.setdefault((r['modo'], r['enlace']), []).append(r)

    rows, cost, turns, model = [], {}, {}, '?'  # custo e turnos por modo (llm, multi)
    papel_tempo, papel_cmds, ciclos = {p: [] for p in PAPEIS}, {p: [] for p in PAPEIS}, []
    for (mode, link), rs in sorted(groups.items()):
        ttr = [float(r['t_fim']) - float(r['t_inj']) for r in rs]
        c = [tuple(map(sum, zip(*[calls(s) for s in stems(r)]))) or (0, 0) for r in rs]
        succ = sum(r['sucesso'] == '1' for r in rs)
        rows.append(f"{ROTULO[mode]} & {link} & {len(rs)} & "
                    f"{100 * succ / len(rs):.0f}\\% & {br(st.mean(ttr))} $\\pm$ {br(st.pstdev(ttr))} & "
                    f"{br(st.mean(x for x, _ in c))} & {sum(d for _, d in c)} \\\\")
        for r in rs:
            fins = [resultado(s) for s in stems(r)]
            if any(fins):
                cost.setdefault(mode, []).append(sum(f.get('total_cost_usd') or 0 for f in fins))
                turns.setdefault(mode, []).append(sum(f.get('num_turns') or 0 for f in fins))
            for s in stems(r):
                model = next((e['model'] for e in events(s) if e.get('type') == 'system' and e.get('model')), model)
            if mode == 'multi':
                ag = arquivos_multi(r['id'])
                ciclos.append(max((k for _, k, _ in ag), default=0))
                for p in PAPEIS:
                    meus = [s for papel, _, s in ag if papel == p]
                    if meus:
                        papel_tempo[p].append(sum((resultado(s).get('duration_ms') or 0) / 1000 for s in meus))
                        papel_cmds[p].append(sum(calls(s)[0] for s in meus))

    fmt = lambda xs: br(st.mean(xs), 2) if xs else '?'
    (OUT / 'resultados.tex').write_text(
        f"\\newcommand{{\\modeloLLM}}{{\\texttt{{{model.replace('_', chr(92) + '_')}}}}}\n"
        f"\\newcommand{{\\custoMedio}}{{{fmt(cost.get('llm'))}}}\n"
        f"\\newcommand{{\\turnosMedios}}{{{fmt(turns.get('llm'))}}}\n"
        f"\\newcommand{{\\custoMulti}}{{{fmt(cost.get('multi'))}}}\n"
        f"\\newcommand{{\\turnosMulti}}{{{fmt(turns.get('multi'))}}}\n"
        f"\\newcommand{{\\ciclosMedios}}{{{br(st.mean(ciclos)) if ciclos else '?'}}}\n"
        f"\\newcommand{{\\linhasResultados}}{{\n" + '\n'.join(rows) + "\n}\n"
        f"\\newcommand{{\\linhasPapeis}}{{" + ''.join(  # sem linha em branco quando não há rodadas multi
            f"\n{PAPEIS[p]} & {br(st.mean(papel_tempo[p]))} & {br(st.mean(papel_cmds[p]))} \\\\"
            for p in PAPEIS if papel_tempo[p]) + "\n}\n", encoding='utf-8')

    modo = 'multi' if any(r['modo'] == 'multi' for r in runs) else 'llm'
    ok = [r['id'] for r in runs if r['modo'] == modo and r['sucesso'] == '1']
    pick = next((i for i in ok if '_r1-r2_' in i), ok[0] if ok else None)
    if pick:
        (OUT / 'trace.txt').write_text((trace_multi(pick) if modo == 'multi' else trace(pick)) + '\n',
                                       encoding='utf-8')
    print('\n'.join(rows), f'\nmodelo={model} custo={ {m: fmt(c) for m, c in cost.items()} } turnos={ {m: fmt(t) for m, t in turns.items()} } trace={pick}')


if __name__ == '__main__':
    main()
