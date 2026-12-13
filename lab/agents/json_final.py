#!/usr/bin/env python3
"""Extrai o último bloco ```json do texto final de um agente (saída stream-json do Claude Code).

  json_final.py <arquivo.jsonl>               imprime o JSON compacto
  json_final.py <arquivo.jsonl> --campo NOME  imprime só o valor do campo
  json_final.py <arquivo.jsonl> --plano       imprime "<nó> <rota>" por item de "mudancas"

Sem texto final, sem bloco ou com JSON inválido: nada na saída e código 1.
"""
import json
import pathlib
import re
import sys

BLOCO = re.compile(r'```json\s*(.*?)```', re.S)


def ultimo_json(texto):
    blocos = BLOCO.findall(texto or '')
    if not blocos:
        return None
    try:
        return json.loads(blocos[-1])
    except json.JSONDecodeError:
        return None


def ler_resultado(caminho):
    """Campo "result" do evento final do stream-json, ou None."""
    texto = None
    for linha in pathlib.Path(caminho).read_text(encoding='utf-8').splitlines():
        try:
            e = json.loads(linha)
        except json.JSONDecodeError:
            continue
        if isinstance(e, dict) and e.get('type') == 'result':
            texto = e.get('result')
    return texto


def plano(diag):
    return [f"{m['no']} {m['rota']}" for m in diag.get('mudancas') or []]


def main(argv):
    caminho, *opcao = argv
    try:
        dados = ultimo_json(ler_resultado(caminho))
    except OSError:
        dados = None
    if not isinstance(dados, dict):
        return 1
    if opcao[:1] == ['--plano']:
        print('\n'.join(plano(dados)))
    elif opcao[:1] == ['--campo']:
        v = dados.get(opcao[1])
        print(json.dumps(v, ensure_ascii=False) if not isinstance(v, str) else v)
    else:
        print(json.dumps(dados, ensure_ascii=False, separators=(',', ':')))
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
