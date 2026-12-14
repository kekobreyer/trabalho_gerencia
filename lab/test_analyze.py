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
rid, limite = 'multi_r1-r2_1_100', 'multi_r2-r4_1_200'
(logs / 'runs.csv').write_text('id,modo,enlace,perda,t_inj,t_fim,sucesso\n'
                               f'{rid},multi,r1-r2,30,1000.0,1090.0,1\n'
                               f'{limite},multi,r2-r4,30,2000.0,2002.0,0\n', encoding='utf-8')
# rodada em que a conta do Claude Code estava no limite de uso: o agente nem começou e ela é descartada
(logs / f'{limite}.diag1.jsonl').write_text(json.dumps(
    {'type': 'rate_limit_event', 'rate_limit_info': {'status': 'rejected'}}) + '\n', encoding='utf-8')
auditorias = {'diag1': ['ALLOW'] * 3, 'exec1': ['ALLOW', 'ALLOW', 'DENY'], 'valid1': ['ALLOW']}
for stem, vereditos in auditorias.items():
    (logs / f'{rid}.{stem}.audit').write_text(
        ''.join(f'{1000 + i}.0 {v} r1 ip route\n' for i, v in enumerate(vereditos)), encoding='utf-8')
    eventos = [{'type': 'system', 'model': 'modelo-teste'},
               {'type': 'assistant', 'message': {'content': [
                   {'type': 'text', 'text': f'Pensamento longo o bastante do agente {stem} sobre a rede'}]}},
               {'type': 'result', 'result': 'fim', 'total_cost_usd': 0.1, 'num_turns': 5, 'duration_ms': 30000}]
    (logs / f'{rid}.{stem}.jsonl').write_text('\n'.join(map(json.dumps, eventos)) + '\n', encoding='utf-8')

analyze.LOGS, analyze.OUT, analyze.LOTE_DESDE = logs, out, 0
analyze.main()
tex = (out / 'resultados.tex').read_text(encoding='utf-8')
assert 'Multiagente & S1 (r1-r2) & 1 & 100\\%' in tex, tex
assert '& 7,0 & 1 & 0,30 \\\\' in tex, tex           # 7 chamadas, 1 negada, US$ 0,30
assert 'S2 (r2-r4) & 0 & \\multicolumn' in tex, tex   # S2 só tem a rodada descartada
assert '\\nLimiteMulti}{1}' in tex, tex
assert 'Executor & S1 & 30,0 & 3,0 & 5,0 & 0,10' in tex, tex
assert '\\custoMulti}{0,30}' in tex, tex          # custo por modo: o multi não entra na média do agente único
assert '\\custoMedio}{?}' in tex, tex
assert '\\turnosMulti}{15,00}' in tex, tex
assert '\\ciclosMedios}{1,0}' in tex, tex
trace = (out / 'trace.txt').read_text(encoding='latin-1')
assert trace.index('[Diagnosticador]') < trace.index('[Executor]') < trace.index('[Validador]'), trace
assert 'Entrega (JSON)' in trace, trace
assert analyze.observacao('20 packets transmitted, 20 received, 0% packet loss\n'
                          '20 packets transmitted, 9 received, 55% packet loss',
                          './mx h1 ping -c 20 10.0.1.1 | tail -2; ./mx r1 ping -c 20 10.0.12.2') == \
    'perda por enlace: h1-r1 0%, r1-r2 55%'
assert rid in [x['id'] for x in painel.listar(logs)]  # o painel lista a rodada multi
print("analyze OK")
