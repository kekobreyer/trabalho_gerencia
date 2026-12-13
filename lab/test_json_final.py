#!/usr/bin/env python3
"""Checagem do extrator do bloco JSON final dos agentes (roda sem Mininet)."""
import json
import pathlib
import subprocess
import sys
import tempfile

AGENTS = pathlib.Path(__file__).parent / 'agents'
sys.path.insert(0, str(AGENTS))
from json_final import plano, ultimo_json  # noqa: E402

assert ultimo_json('ok\n```json\n{"a": 1}\n```\nfim\n```json\n{"a": 2}\n```') == {"a": 2}
assert ultimo_json('sem bloco') is None
assert ultimo_json('```json\n{quebrado\n```') is None
assert plano({"mudancas": [{"no": "r1", "rota": "10.0.2.0/24 via 10.0.13.3"}]}) == ["r1 10.0.2.0/24 via 10.0.13.3"]
assert plano({"acao": "escalar"}) == []


def cli(linhas, *args):
    with tempfile.NamedTemporaryFile('w', suffix='.jsonl', delete=False, encoding='utf-8') as f:
        f.write('\n'.join(json.dumps(l) for l in linhas) + '\n')
    r = subprocess.run([sys.executable, str(AGENTS / 'json_final.py'), f.name, *args],
                       capture_output=True, text=True, encoding='utf-8')
    return r.returncode, r.stdout.strip()


fim = {"type": "result", "result": 'veredito:\n```json\n{"ok": false, "motivo": "perda 4%"}\n```'}
assert cli([{"type": "system"}, fim], '--campo', 'ok') == (0, 'false')
assert cli([fim], '--campo', 'motivo') == (0, 'perda 4%')
assert cli([fim]) == (0, '{"ok":false,"motivo":"perda 4%"}')
assert cli([{"type": "system"}]) == (1, '')
diag = {"type": "result", "result": '```json\n{"acao": "desviar", "mudancas": ['
        '{"no": "r1", "rota": "10.0.2.0/24 via 10.0.13.3"}, {"no": "r4", "rota": "10.0.1.0/24 via 10.0.34.3"}]}\n```'}
assert cli([diag], '--plano') == (0, 'r1 10.0.2.0/24 via 10.0.13.3\nr4 10.0.1.0/24 via 10.0.34.3')
print("json_final OK")
