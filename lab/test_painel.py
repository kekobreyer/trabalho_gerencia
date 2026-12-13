#!/usr/bin/env python3
"""Checagem do painel com rodadas multiagente sintéticas (roda sem Mininet)."""
import json
import pathlib
import sys
import tempfile
from datetime import datetime, timezone

LAB = pathlib.Path(__file__).parent
sys.path[:0] = [str(LAB), str(LAB / 'painel')]
import painel  # noqa: E402

logs = pathlib.Path(tempfile.mkdtemp())
iso = lambda t: datetime.fromtimestamp(t, timezone.utc).isoformat().replace('+00:00', 'Z')


def agente(stem, acoes, final):
    """acoes: [(t, nó, comando mx, saída)]; final: dict do bloco JSON ou None (agente ainda trabalhando)."""
    ev, audit = [{'type': 'system', 'subtype': 'init', 'model': 'modelo-teste'}], []
    for i, (t, no, cmd, saida) in enumerate(acoes):
        tid = f'{stem}-{i}'
        ev.append({'type': 'assistant', 'message': {'content': [
            {'type': 'text', 'text': f'Vou rodar {cmd} em {no}'},
            {'type': 'tool_use', 'id': tid, 'name': 'Bash', 'input': {'command': f'./mx {no} {cmd}'}}]}})
        ev.append({'type': 'user', 'timestamp': iso(t), 'message': {'content': [
            {'type': 'tool_result', 'tool_use_id': tid, 'content': saida}]}})
        audit.append(f'{t - 0.2} ALLOW {no} {cmd}')
    if final is not None:
        texto = 'Resumo.\n```json\n' + json.dumps(final) + '\n```'
        ev.append({'type': 'assistant', 'message': {'content': [{'type': 'text', 'text': texto}]}})
        ev.append({'type': 'result', 'result': texto, 'total_cost_usd': 0.1, 'num_turns': 4})
    (logs / f'{stem}.jsonl').write_text('\n'.join(map(json.dumps, ev)) + '\n', encoding='utf-8')
    (logs / f'{stem}.audit').write_text(''.join(l + '\n' for l in audit), encoding='utf-8')


rid = 'multi_r1-r2_1_1000'
(logs / 'runs.csv').write_text('id,modo,enlace,perda,t_inj,t_fim,sucesso\n'
                               f'{rid},multi,r1-r2,30,1000.0,1100.0,1\n', encoding='utf-8')
diag = {'acao': 'desviar', 'enlace': 'r1-r2', 'perda_medida': 30,
        'mudancas': [{'no': 'r1', 'rota': '10.0.2.0/24 via 10.0.13.3'}]}
agente(f'{rid}.diag1', [(1010, 'h1', 'ping -c 20 -i 0.2 10.0.2.10', '20 packets transmitted, 14 received, 30% packet loss')], diag)
agente(f'{rid}.exec1', [(1050, 'r1', 'ip route replace 10.0.2.0/24 via 10.0.13.3', '')],
       {'aplicadas': [{'no': 'r1', 'comando': 'ip route replace 10.0.2.0/24 via 10.0.13.3'}], 'erros': []})
agente(f'{rid}.valid1', [(1080, 'h1', 'ping -c 50 -i 0.1 10.0.2.10', '50 packets transmitted, 50 received, 0% packet loss')],
       {'ok': True, 'perda_fim_a_fim': 0, 'motivo': 'sem perda'})

r = painel.montar_rodada(logs, rid, painel.ler_csv(logs))
assert r and r['modo'] == 'multi', r
ps = r['passos']
assert [s['papel'] for s in ps if s['tipo'] == 'agente'] == ['diag', 'exec', 'valid'], ps
passagens = [s for s in ps if s['tipo'] == 'passagem']
assert [s['papel'] for s in passagens] == ['diag', 'exec', 'valid']
assert passagens[0]['dados']['acao'] == 'desviar' and passagens[2]['dados']['ok'] is True
acao_exec = next(s for s in ps if s['tipo'] == 'acao' and s.get('papel') == 'exec')
assert acao_exec['fase'] == 'Correção' and 'r3' in acao_exec['estado']['ida'], acao_exec
acao_valid = next(s for s in ps if s['tipo'] == 'acao' and s.get('papel') == 'valid')
assert 'r3' in acao_valid['estado']['ida']          # a rota do executor continua valendo para o validador
rel = [s for s in ps if s['tipo'] == 'relatorio']   # texto final de cada agente, sem o bloco JSON
assert [s['papel'] for s in rel] == ['diag', 'exec', 'valid'] and '```json' not in rel[0]['texto'], rel
assert rel[-1]['fase'] == 'Relatório' and rel[0].get('fase') != 'Relatório', rel
assert all(s.get('papel') for s in ps), [s for s in ps if not s.get('papel')]
assert r['equipe'] == [
    {'papel': 'diag', 'ciclo': 1, 'status': 'concluido', 'chamadas': 1, 'negadas': 0},
    {'papel': 'exec', 'ciclo': 1, 'status': 'concluido', 'chamadas': 1, 'negadas': 0},
    {'papel': 'valid', 'ciclo': 1, 'status': 'aprovado', 'chamadas': 1, 'negadas': 0}], r['equipe']
assert r['ciclos'] == 1 and r['chamadas_mx'] == 3 and round(r['custo'], 2) == 0.3 and r['turnos'] == 12

# rodada ao vivo: só o diagnosticador começou, ainda sem linha no runs.csv
viva = 'multi_r2-r4_1_2000'
agente(f'{viva}.diag1', [(2010, 'h1', 'ping -c 20 -i 0.2 10.0.2.10', '30% packet loss')], None)
ids = {x['id']: x for x in painel.listar(logs)}
assert set(ids) == {rid, viva}, ids
assert ids[viva]['modo'] == 'multi' and ids[viva]['viva'] is True
rv = painel.montar_rodada(logs, viva, painel.ler_csv(logs))
assert [e['status'] for e in rv['equipe']] == ['trabalhando', 'aguardando', 'aguardando'], rv['equipe']
print("painel OK")
