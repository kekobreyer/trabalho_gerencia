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


def trace(rid, width=92):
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
    if len(out) > 14:
        out = out[:13] + ['[...]'] + out[-1:]
    ascii_ = str.maketrans({'↔': '<->', '→': '->', '←': '<-', '—': '--', '–': '-', '…': '...',
                            '“': '"', '”': '"', '‘': "'", '’': "'"})
    return '\n'.join(textwrap.shorten(l.translate(ascii_), width, placeholder=' ...')
                     .encode('latin-1', 'replace').decode('latin-1') for l in out)


def br(x, d=1):
    """Número com vírgula decimal (português)."""
    return f'{x:.{d}f}'.replace('.', ',')


def main():
    runs = list(csv.DictReader(open(LOGS / 'runs.csv', encoding='utf-8')))
    groups = {}
    for r in runs:
        groups.setdefault((r['modo'], r['enlace']), []).append(r)

    rows, cost, turns, model = [], [], [], '?'
    for (mode, link), rs in sorted(groups.items()):
        ttr = [float(r['t_fim']) - float(r['t_inj']) for r in rs]
        c = [calls(r['id']) for r in rs]
        succ = sum(r['sucesso'] == '1' for r in rs)
        rows.append(f"{'Agente LLM' if mode == 'llm' else 'Script estático'} & {link} & {len(rs)} & "
                    f"{100 * succ / len(rs):.0f}\\% & {br(st.mean(ttr))} $\\pm$ {br(st.pstdev(ttr))} & "
                    f"{br(st.mean(x for x, _ in c))} & {sum(d for _, d in c)} \\\\")
        for r in rs:
            for e in events(r['id']):
                if e.get('type') == 'result':
                    cost.append(e.get('total_cost_usd') or 0)
                    turns.append(e.get('num_turns') or 0)
                elif e.get('type') == 'system' and e.get('model'):
                    model = e['model']

    fmt = lambda xs: br(st.mean(xs), 2) if xs else '?'
    (OUT / 'resultados.tex').write_text(
        f"\\newcommand{{\\modeloLLM}}{{\\texttt{{{model.replace('_', chr(92) + '_')}}}}}\n"
        f"\\newcommand{{\\custoMedio}}{{{fmt(cost)}}}\n"
        f"\\newcommand{{\\turnosMedios}}{{{fmt(turns)}}}\n"
        f"\\newcommand{{\\linhasResultados}}{{\n" + '\n'.join(rows) + "\n}\n", encoding='utf-8')

    ok = [r['id'] for r in runs if r['modo'] == 'llm' and r['sucesso'] == '1']
    pick = next((i for i in ok if '_r1-r2_' in i), ok[0] if ok else None)
    if pick:
        (OUT / 'trace.txt').write_text(trace(pick) + '\n', encoding='utf-8')
    print('\n'.join(rows), f'\nmodelo={model} custo={fmt(cost)} turnos={fmt(turns)} trace={pick}')


if __name__ == '__main__':
    main()
