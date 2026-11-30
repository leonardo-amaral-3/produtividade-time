#!/usr/bin/env python3
"""Coletor do resumo semanal de produtividade do time ICSF-Solutions (board = Project 19).

Uso:
    python3 -I coletar.py --desde 2026-05-04 --saida dados.json [--ate AAAA-MM-DD] [--cache DIR] [--sem-peso]

Só lê: usa o `gh` logado (gh pr list, gh api, gh api graphql) e o `node` para o motor do peso
(peso.mjs relatorio, do claude-brain). Nunca edita card, Project ou PR.

As definições reproduzem as do relatório de 11/11/2026 (sessão 3d311685, scripts prod.py, m2.py e o
filtro de hotfix), registradas no cofre como decisões de "relatorio-produtividade":

- entrega: PR revisada que chegou à main (produção) por um release. Em repo com branch `dev`, é a PR
  mergeada na `dev` e o momento em que chega à produção é o merge da primeira PR para a `main` (que não
  seja hotfix) mergeada depois dela e cujo head é `dev` ou que foi aberta depois do merge na dev. Uma PR
  de hotfix (head ou título com "hotfix") direto na main é entrega no próprio merge. Em repo sem `dev`,
  toda PR mergeada na main é entrega no merge. Bots ficam fora (autor app/*, "Version Packages",
  "chore(release)").
- semanas: segunda a domingo no horário de Brasília (UTC-3), como no relatório original.
- fila: PRs mergeadas na dev ainda sem produção, contadas na segunda-feira 00:00 da semana.
- hotfix: PR direto na main, em repo com dev, cujo título começa com fix/hotfix/revert, ou cujo head
  contém "fix", ou cujo título contém " - fix" ou "redeploy" (filtro do relatório original).
- prazo: dias da PR aberta até a produção (mediana), só PRs da dev (sem hotfix e sem repo sem dev).
- bugs: cards do board com Tipo Bug criados desde a virada; dias do card aberto até a última PR ligada
  a ele chegar à produção (mediana, por severidade). Ligação card-PR: closingIssuesReferences,
  "Card: #n" no corpo, ou head "feat/n", "fix-n" etc., sempre no mesmo repo.
- ia: % dos commits (sem merges) da branch dev (ou main) com trailer Co-Authored-By do Claude/Anthropic.
- peso: soma do peso das PRs por pessoa e semana, do motor peso.mjs (semana segunda UTC pela data de
  merge da PR, a partir da virada); distribuicaoPeso: contagem do campo Peso dos itens do board.

Saída (JSON):
{
  "geradoEm": ISO-8601 UTC,
  "desde": "AAAA-MM-DD", "ate": "AAAA-MM-DD" (exclusivo; fim do período dos resumos),
  "virada": "2026-09-07",
  "semanas": [{"semana": segunda (BRT), "parcial": bool, "entregas": n, "fila": n, "hotfix": n,
               "releases": n, "peso": n|null, "commits": n, "commitsClaude": n}],
  "filaAgora": {"total": n, "porRepo": {repo: n}},
  "pessoas": [{"login": str, "semanas": {"AAAA-MM-DD": {"entregas": n, "peso": n|null}}}],
  "resumo": {"antes": {...}, "depois": {...}}   # períodos [desde, 2026-08-31) e [virada, ate)
  "prazo": {"antes": {"mediana", "p75", "p90", "n", "esperaDevMediana"}, "depois": {...}},
  "hotfix": {"antes": {"n", "por100"}, "depois": {...}, "lista": [...]},
  "comparacao": {"leonardo", "leonardoProcessos", "timeProcessos"} -> {"antes", "depois"} por semana,
  "bugs": {"criados", "corrigidosEmProducao", "porSeveridade": {"S1": {"mediana", "n"}, ...}},
  "ia": {"antes": {"claude", "total", "pct"}, "depois": {...}},
  "distribuicaoPeso": {"1": n, "2": n, "3": n, "5": n, "8": n, "semPeso": n},
  "entregas": [{"repo", "pr", "autor", "semana" (segunda BRT da produção), "diasAteProducao" (PR aberta ->
                produção, 1 casa), "noPrazo" (true se entra na mediana do prazo: PR da dev, sem hotfix)}],
  "bugsLista": [{"repo", "card", "severidade" ("S1"|"S2"|"S3"|null), "criado", "semana" (segunda BRT em que
                 a correção chegou à produção), "dias" (card criado -> correção em produção)}]  # sem o corte da virada
  "cards": [{"repo", "card", "peso", "pesoPrevisto", "pesoEntregue" (campos do board), "semana" (segunda BRT
             do merge da última PR que o peso.mjs ligou ao card, ou null), "prs", "prsSemData"}]
}

  "partes": [{"login", "semana" (segunda UTC, a mesma do peso das pessoas), "tipo" ("pr"|"desconto"), "repo", "pr",
              "prUrl", "prTitulo", "card" ("repo#n" ou null se a PR não aponta card), "cardUrl", "cardTitulo",
              "pesoCard", "pesoPrevisto", "pesoEntregue" (do motor do peso), "parte" (2 casas; negativa no
              desconto), "parteExata", "base" ("k de total" da divisão do crédito; null no desconto)}]

As partes saem de partes.mjs (ao lado deste arquivo), que chama o `apurar` do peso.mjs só para ler.
Os cards saem de `peso.mjs calcular --detalhe` sem `--gravar` (só lê) e dos campos Peso do board.
"""
import argparse
import collections as C
import concurrent.futures as cf
import datetime as dt
import json
import os
import re
import statistics as st
import subprocess
import sys
import tempfile

ORG = "ICSF-Solutions"
PROJECT = 19
VIRADA = dt.datetime(2026, 9, 7)
TRANSICAO = dt.datetime(2026, 8, 31)  # semana da virada: fica fora do antes e do depois
# Motor do Peso (pasta peso/ do claude-brain) e regras da ICSF; dá para trocar por variável de ambiente.
PESO_DIR = os.environ.get("PESO_DIR", os.path.join(os.path.dirname(os.path.abspath(__file__)), "motor", "peso"))
PESO_MJS = os.path.join(PESO_DIR, "peso.mjs")
REGRAS = os.environ.get("PESO_REGRAS", os.path.join(os.path.dirname(os.path.abspath(__file__)), "regras.json"))
LEO = "leonardo-amaral-3"
FOLGA_DIAS = 33  # o original buscou PRs desde 01/04 para medir a partir de 04/05


def brt(s):
    """ISO UTC do GitHub -> datetime ingênuo no horário de Brasília."""
    return dt.datetime.fromisoformat(s.replace("Z", "+00:00")).replace(tzinfo=None) - dt.timedelta(hours=3)


def segunda(t):
    t = dt.datetime(t.year, t.month, t.day)
    return t - dt.timedelta(days=t.weekday())


def gh(args, cache=None, nome=None):
    if cache and nome:
        p = os.path.join(cache, nome)
        if os.path.exists(p):
            return open(p, encoding="utf8").read()
    r = subprocess.run(["gh"] + args, capture_output=True, text=True)
    if r.returncode != 0:
        raise RuntimeError(f"gh {' '.join(args[:3])}…: {r.stderr.strip()[:300]}")
    if cache and nome:
        with open(os.path.join(cache, nome), "w", encoding="utf8") as f:
            f.write(r.stdout)
    return r.stdout


# ---------------------------------------------------------------- coleta

def repos(cache):
    return [x["name"] for x in json.loads(gh(["repo", "list", ORG, "--limit", "200", "--json", "name"], cache, "repos.json"))]


def janelas(ini, fim):
    """Meses inteiros: a busca do GitHub devolve no máximo 1000 por consulta."""
    a = ini
    while a < fim:
        b = min(dt.date(a.year + (a.month == 12), a.month % 12 + 1, 1), fim)
        yield a, b - dt.timedelta(days=1)
        a = b


def prs_do_repo(repo, ini, fim, cache):
    out = []
    for a, b in janelas(ini, fim):
        txt = gh(["pr", "list", "-R", f"{ORG}/{repo}", "--state", "merged", "--search", f"merged:{a}..{b}",
                  "--limit", "1000", "--json",
                  "number,author,createdAt,mergedAt,baseRefName,headRefName,title,body,closingIssuesReferences"],
                 cache, f"pr_{repo}_{a}.json")
        L = json.loads(txt)
        if len(L) >= 1000:
            print(f"aviso: {repo} {a}..{b} bateu 1000 PRs", file=sys.stderr)
        out += L
    return out


def commits_do_repo(repo, ini, cache):
    branch = "dev"
    try:
        gh(["api", f"repos/{ORG}/{repo}/branches/dev", "--jq", ".name"], cache, f"br_{repo}.txt")
    except RuntimeError:
        branch = "main"
    txt = gh(["api", "--paginate", f"repos/{ORG}/{repo}/commits?sha={branch}&since={ini}T00:00:00Z&per_page=100",
              "--jq", ".[]|{p:(.parents|length),d:.commit.author.date,m:.commit.message}|@json"],
             cache, f"cm_{repo}.jsonl")
    return [json.loads(l) for l in txt.splitlines() if l.strip()]


Q_BOARD = """query($c:String){organization(login:"%s"){projectV2(number:%d){items(first:100,after:$c){
pageInfo{hasNextPage endCursor} nodes{
 status:fieldValueByName(name:"Status"){... on ProjectV2ItemFieldSingleSelectValue{name}}
 tipo:fieldValueByName(name:"Tipo"){... on ProjectV2ItemFieldSingleSelectValue{name}}
 sev:fieldValueByName(name:"Severidade"){... on ProjectV2ItemFieldSingleSelectValue{name}}
 peso:fieldValueByName(name:"Peso"){... on ProjectV2ItemFieldNumberValue{number} ... on ProjectV2ItemFieldSingleSelectValue{name}}
 previsto:fieldValueByName(name:"Peso previsto"){... on ProjectV2ItemFieldNumberValue{number}}
 entregue:fieldValueByName(name:"Peso entregue"){... on ProjectV2ItemFieldNumberValue{number}}
 content{... on Issue{number createdAt closedAt state stateReason repository{name}}}}}}}}""" % (ORG, PROJECT)


def board(cache):
    itens, cur, pag = [], None, 0
    while True:
        args = ["api", "graphql", "-f", f"query={Q_BOARD}"] + (["-f", f"c={cur}"] if cur else [])
        R = json.loads(gh(args, cache, f"board_{pag}.json"))["data"]["organization"]["projectV2"]["items"]
        itens += R["nodes"]
        if not R["pageInfo"]["hasNextPage"]:
            return itens
        cur, pag = R["pageInfo"]["endCursor"], pag + 1


Q_TITULOS = """query($c:String){organization(login:"%s"){projectV2(number:%d){items(first:100,after:$c){
pageInfo{hasNextPage endCursor} nodes{content{... on Issue{number title repository{name}}}}}}}}""" % (ORG, PROJECT)


def titulos_dos_cards(cache):
    """Título de cada card do board, `org/repo#n` (minúsculo) -> título. Consulta à parte para não mexer no cache do board."""
    out, cur, pag = {}, None, 0
    while True:
        args = ["api", "graphql", "-f", f"query={Q_TITULOS}"] + (["-f", f"c={cur}"] if cur else [])
        R = json.loads(gh(args, cache, f"titulos_{pag}.json"))["data"]["organization"]["projectV2"]["items"]
        for n in R["nodes"]:
            c = n.get("content") or {}
            if "number" in c:
                out[f"{ORG}/{c['repository']['name']}#{c['number']}".lower()] = c["title"]
        if not R["pageInfo"]["hasNextPage"]:
            return out
        cur, pag = R["pageInfo"]["endCursor"], pag + 1


PARTES_MJS = os.path.join(os.path.dirname(os.path.abspath(__file__)), "partes.mjs")


def peso_partes(desde, ate, cache):
    """Lançamentos de peso por PR (partes.mjs: o `apurar` do peso.mjs, só leitura, sem gravar no Project)."""
    saida = os.path.join(cache, "partes_raw.json") if cache else None
    if saida and os.path.exists(saida):
        return json.load(open(saida, encoding="utf8"))
    # paralelo 4: com o padrão (6) uma consulta em lote do motor falhou no gh em 30/11
    cmd = ["node", PARTES_MJS, "--regras", REGRAS, "--org", ORG, "--project", str(PROJECT), "--desde", desde,
           "--paralelo", "4"] + \
          (["--ate", ate] if ate else [])
    r = subprocess.run(cmd, capture_output=True, text=True)
    if r.returncode != 0:
        raise RuntimeError(f"partes.mjs saiu {r.returncode}: {r.stderr.strip()[-400:]}")
    if saida:
        with open(saida, "w", encoding="utf8") as f:
            f.write(r.stdout)
    return json.loads(r.stdout)


def peso_detalhe(desde, ate, cache):
    """`peso.mjs calcular --detalhe` SEM `--gravar`: só lê; devolve, por card, as PRs que o motor ligou a ele."""
    saida = os.path.join(cache, "calc.json") if cache else None
    if saida and os.path.exists(saida):
        return json.load(open(saida, encoding="utf8"))
    cmd = ["node", PESO_MJS, "calcular", "--regras", REGRAS, "--org", ORG, "--project", str(PROJECT),
           "--desde", desde, "--detalhe"] + (["--ate", ate] if ate else [])
    r = subprocess.run(cmd, capture_output=True, text=True)
    if r.returncode != 0:
        raise RuntimeError(f"peso.mjs calcular saiu {r.returncode}: {r.stderr.strip()[-400:]}")
    if saida:
        with open(saida, "w", encoding="utf8") as f:
            f.write(r.stdout)
    return json.loads(r.stdout)


def peso_relatorio(desde, ate, cache):
    saida = os.path.join(cache or tempfile.mkdtemp(), "peso.json")
    if not (cache and os.path.exists(saida)):
        cmd = ["node", PESO_MJS, "relatorio", "--regras", REGRAS, "--org", ORG, "--project", str(PROJECT),
               "--desde", desde, "--formato", "json", "--saida", saida]
        if ate:
            cmd += ["--ate", ate]
        r = subprocess.run(cmd, capture_output=True, text=True)
        if r.returncode != 0:
            raise RuntimeError(f"peso.mjs saiu {r.returncode}: {r.stderr.strip()[-400:]}")
    return json.load(open(saida, encoding="utf8"))


# ---------------------------------------------------------------- regras do relatório original

def eh_bot(p):
    return p["author"]["login"].startswith("app/") or p["title"].startswith("Version Packages") \
        or p["title"].startswith("chore(release)")


def eh_hotfix_entrega(p):  # prod.py: hotfix que conta como entrega no próprio merge
    return p["baseRefName"] == "main" and ("hotfix" in p["headRefName"].lower() or p["title"].lower().startswith("hotfix"))


def eh_correcao_urgente(p):  # filtro do relatório para "correções urgentes na main"
    t, h = p["title"].lower(), p["headRefName"].lower()
    return bool(re.match(r"(fix|hotfix|revert)", t)) or "fix" in h or " - fix" in t or "redeploy" in t


def refs(p):
    s = set(x["number"] for x in p.get("closingIssuesReferences") or [])
    s |= set(int(x) for x in re.findall(r"[Cc]ard:?\**\s*#(\d+)", p.get("body") or ""))
    s |= set(int(x) for x in re.findall(r"^(?:feat|fix|chore|refactor|test|docs|hotfix|release/hotfix)[-/](\d+)", p["headRefName"]))
    return s


def montar_entregas(prs_por_repo):
    deliv, hot, rels = [], [], []
    for r, L in prs_por_repo.items():
        L = [p for p in L if not eh_bot(p)]
        if not L:
            continue
        if any(p["baseRefName"] == "dev" for p in L):
            for p in L:
                if p["baseRefName"] == "main" and eh_correcao_urgente(p):
                    hot.append(dict(repo=r, t=brt(p["mergedAt"]), titulo=p["title"], n=p["number"]))
            R = sorted([p for p in L if p["baseRefName"] == "main" and not eh_hotfix_entrega(p)], key=lambda p: p["mergedAt"])
            rels += [(r, brt(x["mergedAt"])) for x in R]
            for p in L:
                base = dict(repo=r, n=p["number"], a=p["author"]["login"], c=brt(p["createdAt"]), m=brt(p["mergedAt"]), refs=refs(p))
                if eh_hotfix_entrega(p):
                    deliv.append(dict(base, prod=base["m"], dev=True, hot=True))
                    continue
                if p["baseRefName"] != "dev":
                    continue
                prod = None
                for x in R:
                    xm, xc = brt(x["mergedAt"]), brt(x["createdAt"])
                    if xm >= base["m"] and (x["headRefName"] == "dev" or xc >= base["m"]):
                        prod = xm
                        break
                deliv.append(dict(base, prod=prod, dev=True, hot=False))
        else:
            for p in L:
                if p["baseRefName"] != "main":
                    continue
                m = brt(p["mergedAt"])
                deliv.append(dict(repo=r, n=p["number"], a=p["author"]["login"], c=brt(p["createdAt"]), m=m, prod=m,
                                  refs=refs(p), dev=False, hot=False))
    return deliv, hot, rels


def mediana(L, d=1):
    return round(st.median(L), d) if L else None


def pct(L, q):
    L = sorted(L)
    return round(L[min(len(L) - 1, int(q * len(L)))], 1) if L else None


# ---------------------------------------------------------------- principal

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--desde", required=True)
    ap.add_argument("--ate", help="fim exclusivo dos resumos (padrão: segunda da semana atual)")
    ap.add_argument("--saida", required=True)
    ap.add_argument("--cache", help="pasta para guardar/reusar as respostas do gh")
    ap.add_argument("--sem-peso", action="store_true")
    o = ap.parse_args()

    agora_utc = dt.datetime.now(dt.timezone.utc)
    agora = agora_utc.replace(tzinfo=None) - dt.timedelta(hours=3)
    W0 = segunda(dt.datetime.fromisoformat(o.desde))
    END = dt.datetime.fromisoformat(o.ate) if o.ate else segunda(agora)
    corte = min(agora, END) if o.ate else agora  # dado depois de --ate não entra
    if o.cache:
        os.makedirs(o.cache, exist_ok=True)

    nomes = repos(o.cache)
    ini_busca = (W0 - dt.timedelta(days=FOLGA_DIAS)).date()
    fim_busca = (corte + dt.timedelta(days=1)).date()
    with cf.ThreadPoolExecutor(8) as ex:
        fp = {r: ex.submit(prs_do_repo, r, ini_busca, fim_busca, o.cache) for r in nomes}
        fc = {r: ex.submit(commits_do_repo, r, W0.date(), o.cache) for r in nomes}
        fb = ex.submit(board, o.cache)
        prs = {r: [p for p in f.result() if brt(p["mergedAt"]) < corte] for r, f in fp.items()}
        commits = {r: f.result() for r, f in fc.items()}
        itens = fb.result()

    deliv, hot, rels = montar_entregas(prs)
    for e in deliv:  # produção depois do corte ainda é fila
        if e["prod"] and e["prod"] >= corte:
            e["prod"] = None
    hot = [h for h in hot if h["t"] < corte]
    rels = [x for x in rels if x[1] < corte]

    # commits: sem merges, data do autor em BRT
    cms = []
    for r, L in commits.items():
        for c in L:
            if c["p"] > 1:
                continue
            t = brt(c["d"])
            if not (W0 <= t < corte):
                continue
            claude = any(re.match(r"co-authored-by:.*(claude|anthropic)", l.strip(), re.I) for l in c["m"].splitlines())
            cms.append((t, claude))

    # peso
    peso = None
    if not o.sem_peso:
        dp = max(W0, VIRADA).strftime("%Y-%m-%d")
        ap_ = (END - dt.timedelta(days=1)).strftime("%Y-%m-%d") if o.ate else None
        peso = peso_relatorio(dp, ap_, o.cache)
        detalhe = peso_detalhe(dp, ap_, o.cache).get("detalhe", [])
        partes_raw = peso_partes(dp, ap_, o.cache)["linhas"]
    else:
        detalhe, partes_raw = [], []
    peso_time = C.Counter()
    peso_pessoa = C.defaultdict(dict)
    if peso:
        for p in peso["pessoas"]:
            for s, v in p["semanas"].items():
                peso_time[s] += v["peso"]
                peso_pessoa[p["login"]][s] = v["peso"]

    # ---- séries semanais
    semanas, w = [], W0
    fim_series = segunda(corte) + dt.timedelta(days=7)
    while w < fim_series:
        we = w + dt.timedelta(days=7)
        s = w.strftime("%Y-%m-%d")
        ent = [e for e in deliv if e["prod"] and w <= e["prod"] < we]
        fila = sum(1 for e in deliv if e["dev"] and not e["hot"] and e["m"] < w and (e["prod"] is None or e["prod"] >= w))
        cw = [c for t, c in cms if w <= t < we]
        semanas.append(dict(semana=s, parcial=we > corte, entregas=len(ent), fila=fila,
                            hotfix=sum(w <= h["t"] < we for h in hot), releases=sum(w <= t < we for _, t in rels),
                            peso=round(peso_time[s], 2) if peso and w >= VIRADA else None,
                            commits=len(cw), commitsClaude=sum(cw)))
        w = we

    pend = [e for e in deliv if e["dev"] and not e["hot"] and e["prod"] is None]
    fila_agora = dict(total=len(pend), porRepo=dict(C.Counter(e["repo"] for e in pend).most_common()))

    logins = sorted({e["a"] for e in deliv if e["prod"] and W0 <= e["prod"] < corte} | set(peso_pessoa))
    pessoas = []
    for a in logins:
        sem = {}
        for x in semanas:
            w = dt.datetime.fromisoformat(x["semana"])
            n = sum(1 for e in deliv if e["a"] == a and e["prod"] and w <= e["prod"] < w + dt.timedelta(days=7))
            pz = peso_pessoa.get(a, {}).get(x["semana"])
            if n or pz:
                sem[x["semana"]] = dict(entregas=n, peso=pz)
        pessoas.append(dict(login=a, semanas=sem))
    pessoas.sort(key=lambda p: -sum(v["entregas"] for v in p["semanas"].values()))

    # ---- resumos antes x depois (mesmas janelas do relatório)
    nb, na = (TRANSICAO - W0).days / 7, (END - VIRADA).days / 7
    per = {"antes": (W0, TRANSICAO, nb), "depois": (VIRADA, END, na)}
    em = lambda e, a, b: e["prod"] and a <= e["prod"] < b
    resumo, prazo, hotr, comp, ia = {}, {}, {}, {}, {}
    for k, (a, b, n) in per.items():
        E = [e for e in deliv if em(e, a, b)]
        cnt = C.Counter(e["a"] for e in E)
        ativos = {x: v for x, v in cnt.items() if v >= 5}
        resumo[k] = dict(inicio=a.strftime("%Y-%m-%d"), fim=b.strftime("%Y-%m-%d"), semanas=round(n, 2),
                         entregas=len(E), entregasPorSemana=round(len(E) / n, 1) if n else None,
                         devsAtivos=len(ativos),
                         entregasPorDevAtivoPorSemana=round(sum(ativos.values()) / n / len(ativos), 1) if ativos else None,
                         porPessoa=dict(cnt.most_common()))
        lt = [(e["prod"] - e["c"]).total_seconds() / 86400 for e in E if e["dev"] and not e["hot"]]
        esp = [(e["prod"] - e["m"]).total_seconds() / 86400 for e in E if e["dev"] and not e["hot"]]
        prazo[k] = dict(mediana=mediana(lt), p75=pct(lt, .75), p90=pct(lt, .9), n=len(lt), esperaDevMediana=mediana(esp))
        H = [h for h in hot if a <= h["t"] < b]
        hotr[k] = dict(n=len(H), por100=round(100 * len(H) / len(E), 1) if E else None)
        sel = {"leonardo": lambda e: e["a"] == LEO,
               "leonardoProcessos": lambda e: e["a"] == LEO and e["repo"] == "modulo-processos",
               "timeProcessos": lambda e: e["repo"] == "modulo-processos"}
        for nome, f in sel.items():
            comp.setdefault(nome, {})[k] = round(sum(1 for e in E if f(e)) / n, 1) if n else None
        cw = [c for t, c in cms if a <= t < b]
        ia[k] = dict(claude=sum(cw), total=len(cw), pct=round(100 * sum(cw) / len(cw), 1) if cw else None)
    hotr["lista"] = [dict(repo=h["repo"], pr=h["n"], data=h["t"].strftime("%Y-%m-%d"), titulo=h["titulo"])
                     for h in sorted(hot, key=lambda h: h["t"]) if h["t"] >= W0]

    # ---- bugs (board)
    bd = {}
    dist = C.Counter()
    for it in itens:
        pz = it.get("peso") or {}
        v = pz.get("number", pz.get("name"))
        dist[str(int(float(v))) if v not in (None, "") else "semPeso"] += 1
        c = it.get("content") or {}
        if "number" in c:
            bd[(c["repository"]["name"], c["number"])] = dict(
                tipo=(it.get("tipo") or {}).get("name"), sev=(it.get("sev") or {}).get("name"), c=brt(c["createdAt"]))
    ligadas = C.defaultdict(list)
    for e in deliv:
        for n in e["refs"]:
            ligadas[(e["repo"], n)].append(e)
    bp, criados = [], 0
    for k, v in bd.items():
        if not (v["tipo"] and "Bug" in v["tipo"] and VIRADA <= v["c"] < END):
            continue
        criados += 1
        L = ligadas.get(k)
        if not L or any(e["prod"] is None for e in L):
            continue
        p = max(e["prod"] for e in L)
        if p < END:
            bp.append(((p - v["c"]).total_seconds() / 86400, v["sev"]))
    # lista de bugs: todo Bug do board cuja correção chegou à produção dentro das semanas da coleta
    bugs_lista = []
    for (repo, n), v in bd.items():
        if not (v["tipo"] and "Bug" in v["tipo"]):
            continue
        L = ligadas.get((repo, n))
        if not L or any(e["prod"] is None for e in L):
            continue
        p = max(e["prod"] for e in L)
        if W0 <= p < corte:
            bugs_lista.append(dict(repo=repo, card=n, severidade=v["sev"] if v["sev"] in ("S1", "S2", "S3") else None,
                                   criado=v["c"].strftime("%Y-%m-%d"), semana=segunda(p).strftime("%Y-%m-%d"),
                                   dias=round((p - v["c"]).total_seconds() / 86400, 1)))
    bugs_lista.sort(key=lambda b: (b["semana"], b["repo"], b["card"]))

    # cards com Peso no board; semana = segunda (BRT) do merge da última PR que o motor do peso ligou ao card
    merge_pr = {f"{ORG}/{r}#{p['number']}".lower(): brt(p["mergedAt"]) for r, L in prs.items() for p in L}
    autor_pr = {f"{ORG}/{r}#{p['number']}".lower(): p["author"]["login"] for r, L in prs.items() for p in L}
    autores_card = {x["card"]: sorted({autor_pr[y["pr"]] for y in x["prs"] if y["pr"] in autor_pr}) for x in detalhe}
    prs_card = {x["card"]: [merge_pr.get(y["pr"]) for y in x["prs"]] for x in detalhe}
    cards = []
    for it in itens:
        c = it.get("content") or {}
        v = (it.get("peso") or {}).get("number")
        if "number" not in c or v is None:
            continue
        chave = f"{ORG}/{c['repository']['name']}#{c['number']}".lower()
        fechou = c.get("state") == "CLOSED" and c.get("stateReason") == "COMPLETED" and bool(c.get("closedAt"))
        datas = prs_card.get(chave)
        ult = max([t for t in datas if t], default=None) if datas else None
        cards.append(dict(repo=c["repository"]["name"], card=c["number"], peso=v,
                          pesoPrevisto=(it.get("previsto") or {}).get("number"),
                          pesoEntregue=(it.get("entregue") or {}).get("number"),
                          semana=segunda(ult).strftime("%Y-%m-%d") if ult else None,
                          prs=len(datas) if datas is not None else None,
                          prsSemData=sum(1 for t in datas if not t) if datas else 0,
                          # card fechado como concluído: conta na semana (segunda BRT) em que foi fechado
                          fechado=brt(c["closedAt"]).strftime("%Y-%m-%d") if fechou else None,
                          semanaFechado=segunda(brt(c["closedAt"])).strftime("%Y-%m-%d") if fechou else None,
                          autores=autores_card.get(chave, [])))
    cards.sort(key=lambda x: (x["semana"] or "9999", x["repo"], x["card"]))

    # partes: uma linha por lançamento de peso (PR ou desconto de bug), mesma semana do peso das pessoas
    titulo_pr = {f"{ORG}/{r}#{p['number']}".lower(): p["title"] for r, L in prs.items() for p in L}
    titulo_card = titulos_dos_cards(o.cache) if partes_raw else {}
    partes = []
    for l in partes_raw:
        kpr = f"{l['owner']}/{l['repo']}#{l['pr']}".lower()
        repo_card, num_card = (None, None) if l["avulso"] else l["card"].split("/", 1)[1].split("#")
        partes.append(dict(
            login=l["login"], semana=l["semana"], tipo=l["tipo"], repo=l["repo"], pr=l["pr"],
            prUrl=f"https://github.com/{l['owner']}/{l['repo']}/pull/{l['pr']}", prTitulo=titulo_pr.get(kpr),
            card=f"{repo_card}#{num_card}" if repo_card else None,
            cardUrl=f"https://github.com/{ORG}/{repo_card}/issues/{num_card}" if repo_card else None,
            cardTitulo=titulo_card.get(l["card"]) if repo_card else None,
            pesoCard=l["pesoCard"], pesoPrevisto=l["pesoPrevisto"], pesoEntregue=l["pesoEntregue"],
            parte=round(l["parte"], 2) + 0, parteExata=l["parte"],
            base=f"{l['k']} de {l['total']}" if l["tipo"] == "pr" else None))
    partes.sort(key=lambda x: (x["login"], x["semana"], x["repo"], x["pr"], x["tipo"]))

    # lista de entregas (mesma regra da contagem semanal)
    entregas_lista = sorted(
        [dict(repo=e["repo"], pr=e["n"], autor=e["a"], semana=segunda(e["prod"]).strftime("%Y-%m-%d"),
              diasAteProducao=round((e["prod"] - e["c"]).total_seconds() / 86400, 1),
              noPrazo=bool(e["dev"] and not e["hot"]))
         for e in deliv if e["prod"] and W0 <= e["prod"] < fim_series],
        key=lambda x: (x["semana"], x["repo"], x["pr"]))

    bugs = dict(inicio=VIRADA.strftime("%Y-%m-%d"), fim=END.strftime("%Y-%m-%d"), criados=criados,
                corrigidosEmProducao=len(bp), mediana=mediana([x for x, _ in bp]),
                porSeveridade={s: dict(mediana=mediana([x for x, sv in bp if sv == s]), n=sum(sv == s for _, sv in bp))
                               for s in ("S1", "S2", "S3")})

    out = dict(geradoEm=agora_utc.strftime("%Y-%m-%dT%H:%M:%SZ"), desde=W0.strftime("%Y-%m-%d"),
               ate=END.strftime("%Y-%m-%d"), virada=VIRADA.strftime("%Y-%m-%d"),
               semanas=semanas, filaAgora=fila_agora, pessoas=pessoas, resumo=resumo, prazo=prazo, hotfix=hotr,
               comparacao=comp, bugs=bugs, ia=ia,
               entregas=entregas_lista, bugsLista=bugs_lista, cards=cards, partes=partes,
               distribuicaoPeso={k: dist[k] for k in ("1", "2", "3", "5", "8", "semPeso")} |
                                {k: v for k, v in dist.items() if k not in ("1", "2", "3", "5", "8", "semPeso")})
    with open(o.saida, "w", encoding="utf8") as f:
        json.dump(out, f, ensure_ascii=False, indent=1)
    print(f"ok: {len(semanas)} semanas, {sum(x['entregas'] for x in semanas)} entregas, fila agora {fila_agora['total']}")


if __name__ == "__main__":
    main()
