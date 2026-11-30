"""Quebra o dados.json do coletar.py nos cinco arquivos (semanas, pessoas, entregas, bugs, cards) que a página "Produtividade do time" lê.

Uso: python3 -I exportar.py dados.json <pasta-de-saida>

Cada arquivo é {"rows": [...], "meta": [...]}; o meta leva o código do coletar.py e deste script,
para quem abre Sources ver como cada número saiu.
"""
import json
import os
import sys

AQUI = os.path.dirname(os.path.abspath(__file__))


def codigo(nome):
    with open(os.path.join(AQUI, nome), encoding="utf-8") as f:
        return f.read()


def main(entrada, saida):
    d = json.load(open(entrada, encoding="utf-8"))
    os.makedirs(saida, exist_ok=True)
    meta = [
        {"label": "Gerado em", "value": d["geradoEm"]},
        {"label": "Período", "value": f'{d["desde"]} até {d["ate"]} (exclusive); virada da esteira em {d["virada"]}'},
        {"label": "coletar.py", "value": codigo("coletar.py"), "type": "code", "lang": "python"},
        {"label": "exportar.py", "value": codigo("exportar.py"), "type": "code", "lang": "python"},
    ]

    def grava(nome, rows):
        with open(os.path.join(saida, nome), "w", encoding="utf-8") as f:
            json.dump({"rows": rows, "meta": meta}, f, ensure_ascii=False)
        print(nome, len(rows), "linhas")

    semanas = []
    for s in d["semanas"]:
        ia = round(100 * s["commitsClaude"] / s["commits"], 1) if s.get("commits") else None
        semanas.append({
            "semana": s["semana"], "parcial": s["parcial"],
            "entregas": s["entregas"], "fila": s["fila"], "hotfix": s["hotfix"], "releases": s["releases"],
            "peso": s["peso"], "iaPct": ia, "commits": s["commits"], "commitsClaude": s["commitsClaude"],
        })
    grava("semanas.json", semanas)

    pessoas = []
    for p in d["pessoas"]:
        for sem, v in sorted(p["semanas"].items()):
            pessoas.append({"login": p["login"], "semana": sem, "entregas": v.get("entregas", 0), "peso": v.get("peso")})
    grava("pessoas.json", pessoas)

    entregas = [{k: e[k] for k in ("repo", "pr", "autor", "semana", "diasAteProducao", "noPrazo")} for e in d["entregas"]]
    grava("entregas.json", entregas)
    # conferência: a soma das linhas por semana tem de bater com semanas.entregas
    por_semana = {}
    for e in entregas:
        por_semana[e["semana"]] = por_semana.get(e["semana"], 0) + 1
    difs = [(s["semana"], s["entregas"], por_semana.get(s["semana"], 0)) for s in semanas
            if s["entregas"] != por_semana.get(s["semana"], 0)]
    fora = set(por_semana) - {s["semana"] for s in semanas}
    if difs or fora:
        print("AVISO: entregas.json não bate com semanas.json:", difs, sorted(fora), file=sys.stderr)
    else:
        print("conferência: entregas.json bate com semanas.entregas em todas as", len(semanas), "semanas")

    campos = ("login", "semana", "tipo", "repo", "pr", "prUrl", "prTitulo", "card", "cardUrl", "cardTitulo",
              "pesoCard", "pesoPrevisto", "pesoEntregue", "parte", "base")
    grava("partes.json", [{k: x[k] for k in campos} for x in d.get("partes", [])])
    # conferência: soma das partes por (login, semana) = peso de pessoas.json (tolerância 0,01)
    soma, soma2 = {}, {}
    for x in d.get("partes", []):
        k = (x["login"], x["semana"])
        soma[k] = soma.get(k, 0) + x["parteExata"]
        soma2[k] = soma2.get(k, 0) + x["parte"]
    ruins, ruins2 = [], []
    for linha in pessoas:
        k = (linha["login"], linha["semana"])
        if linha["peso"] is None and k not in soma:
            continue
        alvo = linha["peso"] or 0
        if abs(soma.get(k, 0) - alvo) > 0.01:
            ruins.append((k, alvo, round(soma.get(k, 0), 2)))
        if abs(soma2.get(k, 0) - alvo) > 0.01:
            ruins2.append((k, alvo, round(soma2.get(k, 0), 2)))
    sem_linha = [k for k in soma if k not in {(l["login"], l["semana"]) for l in pessoas} and abs(soma[k]) > 0.01]
    if ruins or sem_linha:
        print("AVISO: partes.json não bate com o peso de pessoas.json:", ruins, "sem linha em pessoas:", sem_linha, file=sys.stderr)
    else:
        print("conferência: soma exata das partes = peso de pessoas.json em todas as", len(pessoas), "linhas")
    if ruins2:
        print("aviso: com a parte arredondada a 2 casas,", len(ruins2), "linhas passam de 0,01:", ruins2[:10], file=sys.stderr)

    grava("bugs.json", [{k: b[k] for k in ("repo", "card", "severidade", "semana", "dias")} for b in d["bugsLista"]])
    # autores vai como texto separado por vírgula: a página lê lista aninhada de arquivo como texto JSON
    grava("cards.json", [{**{k: c[k] for k in ("repo", "card", "peso", "pesoPrevisto", "pesoEntregue", "semana", "fechado", "semanaFechado")},
                          "autores": ",".join(c.get("autores") or [])} for c in d["cards"]])


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2])
