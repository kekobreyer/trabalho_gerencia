#!/usr/bin/env python3
"""Checagem do analyze.py com uma rodada multiagente sintética (roda sem Mininet)."""
import json
import pathlib
import sys
import tempfile

LAB = pathlib.Path(__file__).parent
sys.path[:0] = [str(LAB), str(LAB / 'painel')]
import analyze  # noqa: E402
import painel  # noqa: E402

tmp = pathlib.Path(tempfile.mkdtemp())
logs, out = tmp / 'logs', tmp / 'out'
logs.mkdir(), out.mkdir()
rid = 'multi_r1-r2_1_100'
(logs / 'runs.csv').write_text('id,modo,enlace,perda,t_inj,t_fim,sucesso\n'
                               f'{rid},multi,r1-r2,30,1000.0,1090.0,1\n', encoding='utf-8')
auditorias = {'diag1': ['ALLOW'] * 3, 'exec1': ['ALLOW', 'ALLOW', 'DENY'], 'valid1': ['ALLOW']}
for stem, vereditos in auditorias.items():
    (logs / f'{rid}.{stem}.audit').write_text(
        ''.join(f'{1000 + i}.0 {v} r1 ip route\n' for i, v in enumerate(vereditos)), encoding='utf-8')
    eventos = [{'type': 'system', 'model': 'modelo-teste'},
               {'type': 'assistant', 'message': {'content': [
                   {'type': 'text', 'text': f'Pensamento longo o bastante do agente {stem} sobre a rede'}]}},
               {'type': 'result', 'result': 'fim', 'total_cost_usd': 0.1, 'num_turns': 5, 'duration_ms': 30000}]
    (logs / f'{rid}.{stem}.jsonl').write_text('\n'.join(map(json.dumps, eventos)) + '\n', encoding='utf-8')

analyze.LOGS, analyze.OUT = logs, out
analyze.main()
tex = (out / 'resultados.tex').read_text(encoding='utf-8')
assert 'Multiagente & r1-r2 & 1 & 100\\%' in tex, tex
assert '& 7,0 & 1 \\\\' in tex, tex                  # 7 chamadas, 1 negada
assert 'Executor & 30,0 & 3,0' in tex, tex
assert '\\custoMulti}{0,30}' in tex, tex          # custo por modo: o multi não entra na média do agente único
assert '\\custoMedio}{?}' in tex, tex
assert '\\turnosMulti}{15,00}' in tex, tex
assert '\\ciclosMedios}{1,0}' in tex, tex
trace = (out / 'trace.txt').read_text(encoding='latin-1')
assert trace.index('[Diagnosticador]') < trace.index('[Executor]') < trace.index('[Validador]'), trace
assert [x['id'] for x in painel.listar(logs)] == [rid]  # o painel lista a rodada multi
print("analyze OK")
