#!/usr/bin/env python3
"""
ROBO DO CATALOGO PRONTO (CINE GO!) — fase 1.

O app montava o catalogo SOZINHO, em cada aparelho: lia ~1.300 arquivos,
juntava os titulos repetidos, aplicava os metadados e ainda perguntava ao
TMDB pelos ~20 mil titulos sem ficha. Este robo faz TUDO isso aqui, uma
vez, e publica o catalogo PRONTO:

  catalogo_pronto.bin  o catalogo montado, no MESMO formato da "foto" que
                       o app ja sabe abrir rapido (FotoDoCatalogo.kt);
  pronto.json          a versao (o app so confere ESTE arquivo pequeno,
                       em vez de ~1.270 arquivos) + as marcas que o app
                       anota ao montar (novelas, capas da aba tematica,
                       poster em alta).

FASE 3: as fontes das APIs (VIDARA do vidara.json, REDEMUVI e MGB AUTO dos
mapas do MATRIX) ja vao DENTRO do catalogo — o aparelho nao baixa nem aplica
esses mapas (scripts/apis_no_catalogo.py, o mesmo passo a passo do app).

FASE 2 (no pronto.json, sem mexer no catalogo):
  • EM ALTA da semana e de hoje (TMDB trending), para os destaques: o app
    nao pergunta mais ao TMDB a cada abertura;
  • GRANDES ESTRELAS: onde cada pessoa do atores.json atuou (so o que existe
    no catalogo) e a foto — o app nao pergunta mais pessoa por pessoa.
  Mudou so isso (o catalogo nao)? Publica so o pronto.json (o .bin fica).

A MONTAGEM e a do app, passo a passo (scripts/montagem_catalogo.py) —
conferida titulo a titulo contra o codigo do proprio app: mesma lista,
mesma ordem, mesmas fontes.

AS FICHAS: o titulo que o metadados.json nao traz e perguntado ao TMDB
AQUI (como o app fazia em cada aparelho), com as mesmas regras do app
(nome, capa, fundo, data, nota, generos, redes + onde passa no Brasil). As
respostas ficam guardadas (cache do Actions) e so sao perguntadas de novo
depois de [REVER_DIAS].

Na duvida, NAO publica (o pronto anterior continua valendo; e o app, sem
pronto, monta sozinho como antes):
  • o JSON principal nao baixou, ou falhas demais;
  • algum arquivo nao e JSON valido (o app leria pela metade);
  • o catalogo encolheu demais de uma vez (mais de 30%).

Segredos: TMDB_TOKEN (ou TMDB_KEY) nos Secrets. Nada de senha nos arquivos.

Uso: python scripts/catalogo_pronto.py --saida pronto_saida
     (escreve pronto_saida/MUDOU quando ha um pronto novo para publicar)
"""
import argparse
import concurrent.futures as cf
import gzip
import hashlib
import io
import json
import os
import struct
import sys
import threading
import time
import urllib.error
import urllib.request

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import montagem_catalogo as M          # noqa: E402
import pacote_catalogo as P            # noqa: E402
import apis_no_catalogo as A           # noqa: E402

MATRIX_RAW = "https://raw.githubusercontent.com/RAPOSO-PAUL/TeamViannaREPO/refs/heads/main/MATRIX/"
PRONTO_ATUAL = "https://github.com/RAPOSO-PAUL/TeamViannaREPO/releases/download/pronto/pronto.json"

# ---- o formato da foto (FotoDoCatalogo.kt) ----
MARCA = 0x43474F21          # "CGO!"
FIM = 0x46494D21            # "FIM!"
VERSAO_FORMATO = 2
DO_ROBO = -7                # "versao do app que gravou" = feito pelo robo
FORMATO_PRONTO = 1          # o formato do pronto.json (o app recusa outro)

# ---- TMDB ----
API = "https://api.themoviedb.org/3"
JUNTAS = 12
REVER_DIAS = 15
NAO_EXISTE_REVER_DIAS = 30
PRAZO_TMDB_S = 20 * 60
LIMITE_TMDB = 30000
ENCOLHEU_DEMAIS = 0.30


def log(*a):
    print(*a, flush=True)


# ---------------------------------------------------------------------------
# as fichas do TMDB (as mesmas regras do Tmdb.completar do app)
# ---------------------------------------------------------------------------
_RX_SUFIXOS = [
    r"(?i)\s+(basic|standard|premium)?\s*with\s+ads$",
    r"(?i)\s+amazon\s+channel$",
    r"(?i)\s+apple\s+tv\s+channel$",
    r"(?i)\s+roku\s+premium\s+channel$",
    r"(?i)\s+standard$",
    r"(?i)\s+basic$",
]


def limpar_provedor(nome):
    import re
    n = nome.strip()
    mudou = True
    while mudou:
        mudou = False
        for r in _RX_SUFIXOS:
            novo = re.sub(r, "", n).strip()
            if novo != n and novo:
                n = novo
                mudou = True
    return n or None


def ficha_do_tmdb(d, serie):
    """a resposta do TMDB -> a ficha no formato do metadados.json"""
    nome = (d.get("name") if serie else d.get("title")) or None
    original = (d.get("original_name") if serie else d.get("original_title")) or None
    data = (d.get("first_air_date") if serie else d.get("release_date")) or ""
    gen = [g.get("name") for g in (d.get("genres") or []) if isinstance(g, dict) and g.get("name")]
    redes = []
    if serie:
        redes += [r.get("name") for r in (d.get("networks") or []) if isinstance(r, dict) and (r.get("name") or "").strip()]
    br = ((d.get("watch/providers") or {}).get("results") or {}).get("BR") or {}
    for grupo in ("flatrate", "ads", "free"):
        for p in br.get(grupo) or []:
            n = limpar_provedor(p.get("provider_name") or "") if isinstance(p, dict) else None
            if n:
                redes.append(n)
    vistos, unicas = set(), []
    for r in redes:
        if r not in vistos:
            vistos.add(r)
            unicas.append(r)
    f = {"n": nome}
    if original and original != nome:
        f["o"] = original
    if d.get("poster_path"):
        f["capa"] = d["poster_path"]
    if d.get("backdrop_path"):
        f["fundo"] = d["backdrop_path"]
    if data:
        f["data"] = data
    nota = d.get("vote_average") or 0
    if nota > 0:
        f["nota"] = round(float(nota), 3)
    if gen:
        f["gen"] = gen
    if unicas:
        f["redes"] = unicas
    return f


class Tmdb:
    def __init__(self):
        self.token = os.environ.get("TMDB_TOKEN", "").strip()
        self.chave = os.environ.get("TMDB_KEY", "").strip()
        self.trava = threading.Lock()
        self.pedidos = 0

    @property
    def ligado(self):
        return bool(self.token or self.chave)

    def pedir(self, tipo, tid):
        return self.get("/%s/%d?append_to_response=watch/providers&language=pt-BR" % (tipo, tid))

    def get(self, caminho):
        url = API + caminho
        if self.chave and not self.token:
            url += "&api_key=" + self.chave
        cab = {"accept": "application/json", "User-Agent": "TVEminem/1.0"}
        if self.token:
            cab["Authorization"] = "Bearer " + self.token
        for t in range(4):
            try:
                with self.trava:
                    self.pedidos += 1
                with urllib.request.urlopen(urllib.request.Request(url, headers=cab), timeout=25) as r:
                    return json.loads(r.read().decode("utf-8"))
            except urllib.error.HTTPError as e:
                if e.code == 404:
                    return {"__404": True}
                if e.code == 429:
                    time.sleep(2 + 2 * t)
                    continue
                if e.code in (401, 403):
                    raise SystemExit("TMDB recusou a chave (HTTP %d) — confira TMDB_TOKEN/TMDB_KEY" % e.code)
            except Exception:
                pass
            time.sleep(1 + t)
        return None


def completar_fichas(lista, arquivo_cache):
    """os titulos sem ficha: guardado (se novo) ou TMDB. Devolve (do guardado, do TMDB, faltaram)."""
    try:
        guardadas = json.load(open(arquivo_cache)) if os.path.exists(arquivo_cache) else {}
    except Exception:
        guardadas = {}
    agora = int(time.time())
    sem = [t for t in lista if not t.tem_ficha and t.tmdb_id > 0]
    perguntar = []
    usadas = 0
    for t in sem:
        k = ("t" if t.serie else "m") + str(t.tmdb_id)
        g = guardadas.get(k)
        if g is not None:
            idade = agora - g.get("t", 0)
            limite = (NAO_EXISTE_REVER_DIAS if "x" in g.get("f", {}) else REVER_DIAS) * 86400
            if idade < limite:
                continue
        perguntar.append((k, t))
    api = Tmdb()
    novas = 0
    if perguntar and not api.ligado:
        log("aviso: sem TMDB_TOKEN/TMDB_KEY — %d títulos ficam sem ficha (o app pergunta, como antes)" % len(perguntar))
        perguntar = []
    perguntar = perguntar[:LIMITE_TMDB]
    inicio = time.time()

    def uma(par):
        k, t = par
        if time.time() - inicio > PRAZO_TMDB_S:
            return k, None
        d = api.pedir("tv" if t.serie else "movie", t.tmdb_id)
        if d is None:
            return k, None
        if d.get("__404"):
            return k, {"x": 404}
        return k, ficha_do_tmdb(d, t.serie)

    if perguntar:
        log("TMDB: %d títulos sem ficha para perguntar" % len(perguntar))
        with cf.ThreadPoolExecutor(JUNTAS) as pool:
            for k, f in pool.map(uma, perguntar):
                if f is not None:
                    guardadas[k] = {"t": agora, "f": f}
                    novas += 1
    # aplica (o guardado + o que acabou de chegar) com a MESMA regra do Metadados.aplicar
    for t in sem:
        g = guardadas.get(("t" if t.serie else "m") + str(t.tmdb_id))
        if g is None:
            continue
        f = M.ficha_do_metadados(g["f"])
        if f["nao_existe"]:
            continue
        M.aplicar_ficha(t, f)
        usadas += 1
    try:
        tmp = arquivo_cache + ".tmp"
        json.dump(guardadas, open(tmp, "w"), ensure_ascii=False, separators=(",", ":"))
        os.replace(tmp, arquivo_cache)
    except Exception as e:
        log("aviso: não gravou o cache das fichas (%s)" % e)
    faltaram = sum(1 for t in lista if not t.tem_ficha and t.tmdb_id > 0)
    return usadas, novas, faltaram, api.pedidos


# ---------------------------------------------------------------------------
# FASE 2: EM ALTA (Tmdb.emAlta do app: 5 paginas, a ordem do TMDB)
# ---------------------------------------------------------------------------
def em_alta(api):
    saida = {}
    for tipo in ("movie", "tv"):
        saida[tipo] = {}
        for janela in ("week", "day"):
            ids, vistos = [], set()
            for p in range(1, 6):
                d = api.get("/trending/%s/%s?page=%d&language=pt-BR" % (tipo, janela, p))
                if not d or d.get("__404"):
                    break
                for r in d.get("results") or []:
                    i = r.get("id") if isinstance(r, dict) else None
                    if isinstance(i, int) and i > 0 and i not in vistos:
                        vistos.add(i)
                        ids.append(i)
                if p >= (d.get("total_pages") or 1):
                    break
            if not ids:
                return None          # TMDB sem resposta: o app pergunta, como antes
            saida[tipo][janela] = ids
    saida["gerado"] = int(time.time())
    return saida


# ---------------------------------------------------------------------------
# FASE 2: GRANDES ESTRELAS (Estrelas.interpretar + Tmdb.atuacoes do app)
# ---------------------------------------------------------------------------
def _pessoas_do_atores(bruto):
    """os numeros das pessoas do atores.json (a mesma leitura do app)"""
    if isinstance(bruto, list):
        arr = bruto
    elif isinstance(bruto, dict):
        arr = None
        for k in ("atores", "estrelas", "grandes_estrelas", "actors"):
            if isinstance(bruto.get(k), list):
                arr = bruto[k]
                break
    else:
        arr = None
    pessoas = []
    for o in arr or []:
        if not isinstance(o, dict):
            continue
        if M.texto(o, "nome", "name") is None:
            continue
        p = M.opt_int(o, "tmdb_id", M.opt_int(o, "tmdb", M.opt_int(o, "pessoa", M.opt_int(o, "id", 0))))
        if p > 0 and p not in pessoas:
            pessoas.append(p)
    return pessoas


def estrelas(api, mo, lista, arquivo_cache):
    if mo.fonte_estrelas is None:
        return None
    f = mo.fonte_estrelas
    if isinstance(f, str):
        url = M.resolver(mo.base_estrelas or "", f) or f
        try:
            corpo, _ = P.baixar(url)
            bruto = json.loads(corpo.decode("utf-8-sig", errors="replace"))
        except Exception as e:
            log("aviso: atores.json não lido (%s)" % str(e)[:80])
            return None
    else:
        bruto = f
    pessoas = _pessoas_do_atores(bruto)
    if not pessoas:
        return None
    try:
        guardadas = json.load(open(arquivo_cache)) if os.path.exists(arquivo_cache) else {}
    except Exception:
        guardadas = {}
    agora = int(time.time())
    no_catalogo_f = {t.tmdb_id for t in lista if not t.serie and t.tmdb_id > 0}
    no_catalogo_s = {t.tmdb_id for t in lista if t.serie and t.tmdb_id > 0}
    saida = {}
    for p in pessoas:
        k = str(p)
        g = guardadas.get(k)
        if g is None or agora - g.get("t", 0) > 14 * 86400:
            d = api.get("/person/%d?append_to_response=combined_credits&language=pt-BR" % p) if api.ligado else None
            if d is not None and not d.get("__404"):
                filmes, series = [], []
                for c in ((d.get("combined_credits") or {}).get("cast") or []):
                    i = c.get("id") if isinstance(c, dict) else None
                    if not isinstance(i, int) or i <= 0:
                        continue
                    if c.get("media_type") == "movie":
                        filmes.append(i)
                    elif c.get("media_type") == "tv":
                        series.append(i)
                g = {"t": agora, "foto": d.get("profile_path") or None, "filmes": filmes, "series": series}
                guardadas[k] = g
        if g is None:
            continue           # sem resposta: o app pergunta essa pessoa, como antes
        saida[k] = {
            "foto": g.get("foto"),
            "filmes": sorted(set(i for i in g.get("filmes", []) if i in no_catalogo_f)),
            "series": sorted(set(i for i in g.get("series", []) if i in no_catalogo_s)),
        }
    try:
        tmp = arquivo_cache + ".tmp"
        json.dump(guardadas, open(tmp, "w"), separators=(",", ":"))
        os.replace(tmp, arquivo_cache)
    except Exception:
        pass
    return saida


# ---------------------------------------------------------------------------
# o arquivo da foto (FotoDoCatalogo.gravar)
# ---------------------------------------------------------------------------
INT_MIN = -2 ** 31


class Escritor:
    def __init__(self):
        self.b = io.BytesIO()

    def int(self, v):
        self.b.write(struct.pack(">i", v))

    def long(self, v):
        self.b.write(struct.pack(">q", v))

    def bool(self, v):
        self.b.write(b"\x01" if v else b"\x00")

    def double(self, v):
        self.b.write(struct.pack(">d", v))

    def texto(self, v):
        if v is None:
            self.int(-1)
            return
        b = v.encode("utf-8", "replace")
        self.int(len(b))
        self.b.write(b)

    def lista(self, l):
        self.int(len(l))
        for x in l:
            self.texto(x)


def gravar_foto(lista, arquivos):
    e = Escritor()
    e.int(MARCA)
    e.int(VERSAO_FORMATO)
    e.long(DO_ROBO)
    e.int(len(arquivos))
    for a in arquivos:
        e.texto(a)
    e.int(len(lista))
    for t in lista:
        e.int(t.tmdb_id)
        e.texto(t.nome)
        e.bool(t.serie)
        e.int(len(t.fontes))
        for f in t.fontes:
            e.texto(f.nome)
            e.texto(f.url)
            e.bool(f.eh_torrent)
            e.int(f.temporada if f.temporada is not None else INT_MIN)
            e.int(f.episodio if f.episodio is not None else INT_MIN)
            e.bool(f.eh_embed)
        e.texto(t.youtube)
        e.texto(t.colecao)
        e.lista(t.kids)
        e.texto(t.adicionado_em)
        e.texto(t.detalhe)
        e.lista(t.streamings)
        e.texto(t.nome_original)
        e.texto(t.capa)
        e.texto(t.fundo)
        e.int(t.ano if t.ano is not None else INT_MIN)
        e.texto(t.lancamento)
        e.double(t.nota if t.nota is not None else float("nan"))
        e.lista(t.generos)
        e.lista(t.redes)
        e.bool(t.tem_ficha)
        e.bool(t.anime)
    e.int(FIM)
    # gzip sem data/nome: o mesmo catalogo da sempre o mesmo arquivo
    saida = io.BytesIO()
    with gzip.GzipFile(fileobj=saida, mode="wb", compresslevel=9, mtime=0, filename="") as gz:
        gz.write(e.b.getvalue())
    return saida.getvalue()


def pronto_anterior():
    try:
        req = urllib.request.Request(PRONTO_ATUAL, headers={"User-Agent": "TVEminem/1.0"})
        with urllib.request.urlopen(req, timeout=60) as r:
            return json.loads(r.read().decode("utf-8"))
    except Exception as e:
        log("pronto anterior: não lido (%s)" % str(e)[:80])
        return None


def despejar(lista, caminho):
    """(teste) os titulos em texto, no mesmo jeito do conferidor do app"""
    def q(s):
        if s is None:
            return "null"
        out = ['"']
        for c in s:
            if c == '"': out.append('\\"')
            elif c == '\\': out.append('\\\\')
            elif c == '\n': out.append('\\n')
            elif c == '\r': out.append('\\r')
            elif c == '\t': out.append('\\t')
            elif c < ' ': out.append('\\u%04x' % ord(c))
            else: out.append(c)
        out.append('"')
        return ''.join(out)
    ql = lambda l: '[' + ','.join(q(x) for x in l) + ']'
    b = lambda v: 'true' if v else 'false'
    n = lambda v: 'null' if v is None else str(v)
    d = lambda v: 'null' if v is None else M._java_double(v)
    with open(caminho, 'w') as w:
        for t in lista:
            w.write('{"id":%d,"nome":%s,"serie":%s,"youtube":%s,"colecao":%s,"kids":%s,"add":%s,"detalhe":%s,"streamings":%s,"anime":%s' % (
                t.tmdb_id, q(t.nome), b(t.serie), q(t.youtube), q(t.colecao), ql(t.kids), q(t.adicionado_em), q(t.detalhe), ql(t.streamings), b(t.anime)))
            w.write(',"original":%s,"capa":%s,"fundo":%s,"ano":%s,"lanc":%s,"nota":%s,"gen":%s,"redes":%s,"ficha":%s' % (
                q(t.nome_original), q(t.capa), q(t.fundo), n(t.ano), q(t.lancamento), d(t.nota), ql(t.generos), ql(t.redes), b(t.tem_ficha)))
            w.write(',"fontes":[' + ','.join('[%s,%s,%s,%s,%s,%s]' % (q(f.nome), q(f.url), b(f.eh_torrent), n(f.temporada), n(f.episodio), b(f.eh_embed)) for f in t.fontes) + ']}\n')


# ---------------------------------------------------------------------------
def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--saida", default="pronto_saida")
    ap.add_argument("--cache", default=".robo_pronto/fichas.json")
    ap.add_argument("--sempre", action="store_true")
    ap.add_argument("--despejar", help="(teste) grava os titulos em texto, para conferir com o app")
    a = ap.parse_args()
    os.makedirs(a.saida, exist_ok=True)
    os.makedirs(os.path.dirname(a.cache) or ".", exist_ok=True)
    marca = os.path.join(a.saida, "MUDOU")
    for velho in (marca, os.path.join(a.saida, "MUDOU_BIN")):
        if os.path.exists(velho):
            os.remove(velho)

    t0 = time.time()
    # 1) os arquivos (o mesmo caminho do robo do pacote)
    arquivos, sumidos, falhas, estourou = P.montar()
    log("arquivos: %d em %.0f s | não existem: %d | falhas: %d" % (len(arquivos), time.time() - t0, len(sumidos), len(falhas)))
    if M.URL not in arquivos:
        log("ERRO: o JSON principal não baixou — nada publicado")
        return 1
    total = len(arquivos) + len(falhas)
    if estourou or (falhas and len(falhas) / max(1, total) > P.FALHAS_TOLERADAS):
        log("ERRO: falhas demais (%d) — nada publicado" % len(falhas))
        return 1

    invalidos = []
    cacheados = {}

    def ler(u):
        if u in cacheados:
            return cacheados[u]
        par = arquivos.get(u)
        if par is None:
            return None             # o app tambem nao acha (404 / falhou)
        try:
            v = json.loads(par[0].decode("utf-8-sig", errors="replace"))
        except Exception as e:
            invalidos.append((u, str(e)[:100]))
            v = None
        cacheados[u] = v
        return v

    # 2) a montagem (a do app)
    mo = M.Montagem(ler)
    lista = mo.carregar()
    if invalidos:
        for u, e in invalidos[:10]:
            log("  JSON inválido: %s (%s)" % (u, e))
        log("ERRO: %d arquivo(s) com JSON inválido — o app leria pela metade; nada publicado" % len(invalidos))
        return 1
    if not lista:
        log("ERRO: nenhum título — nada publicado")
        return 1

    # 3) os metadados (Metadados.aplicar)
    filmes, series = {}, {}
    if mo.endereco_metadados and mo.endereco_metadados in arquivos:
        try:
            dados = json.loads(arquivos[mo.endereco_metadados][0].decode("utf-8-sig"))
            for bloco, dest in (("movie", filmes), ("tv", series)):
                for k, v in (dados.get(bloco) or {}).items():
                    try:
                        kid = int(k)
                    except ValueError:
                        continue
                    if isinstance(v, dict):
                        dest[kid] = M.ficha_do_metadados(v)
        except Exception as e:
            log("aviso: metadados.json não lido (%s)" % str(e)[:80])
    com_meta = M.aplicar_metadados(lista, filmes, series)

    # 4) as fichas que faltam (TMDB, com o guardado)
    usadas, novas, faltaram, pedidos = completar_fichas(lista, a.cache)
    log("títulos: %d | metadados: %d | fichas do robô: %d (%d novas, %d pedidos ao TMDB) | sem ficha: %d"
        % (len(lista), com_meta, usadas, novas, pedidos, faltaram))

    # 4b) FASE 2: em alta e grandes estrelas (vao no pronto.json)
    api = Tmdb()
    alta = em_alta(api) if api.ligado else None
    est = estrelas(api, mo, lista, os.path.join(os.path.dirname(a.cache) or ".", "estrelas.json"))
    log("em alta: %s | grandes estrelas: %s" % (
        "ok" if alta else "não (o app pergunta ao TMDB)",
        "%d pessoas" % len(est) if est is not None else "não (o app pergunta ao TMDB)"))

    # 4c) FASE 3: as fontes das APIs dentro do catalogo (a ordem do app)
    raiz_repo = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

    def ler_matrix(nome):
        local = os.path.join(raiz_repo, "MATRIX", nome)
        try:
            if os.path.isfile(local):
                with open(local, "rb") as f:
                    return f.read().decode("utf-8", errors="replace")
            corpo, _ = P.baixar(MATRIX_RAW + nome)
            return corpo.decode("utf-8", errors="replace") if corpo is not None else None
        except Exception as e:
            log("aviso: %s não lido (%s)" % (nome, str(e)[:80]))
            return None
    apis = A.aplicar_tudo(lista, ler_matrix, log=log)

    # 5) a trava do "encolheu demais"
    antes = pronto_anterior()
    if antes and not a.sempre:
        n_antes = antes.get("titulos") or 0
        if n_antes and len(lista) < n_antes * (1 - ENCOLHEU_DEMAIS):
            log("ERRO: o catálogo caiu de %d para %d títulos de uma vez — nada publicado (confira o JSON; --sempre força)"
                % (n_antes, len(lista)))
            return 1

    # 6) o arquivo e a versao
    lidos = [u for u in mo.visitados_ordem if u.startswith("http")]
    dados = gravar_foto(lista, lidos)
    sha = hashlib.sha256(dados).hexdigest()
    novelas = mo.novelas.resultado()
    pronto = {
        "formato": FORMATO_PRONTO,
        "versao": sha[:20],
        "sha256": sha,
        "bytes": len(dados),
        "titulos": len(lista),
        "sem_ficha": faltaram,
        "gerado": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "raiz": M.URL,
        "novelas": novelas,
        "capas_do_tema": mo.capas.resultado(),
        "poster_em_alta": mo.poster.resultado(),
        "apis": apis,
        "em_alta": alta,
        "estrelas": est,
    }
    log("catalogo_pronto.bin: %.1f MB · versão %s" % (len(dados) / 1e6, pronto["versao"]))
    if a.despejar:
        despejar(lista, a.despejar)
    def sem_hora(d):
        d = dict(d or {})
        d.pop("gerado", None)
        if isinstance(d.get("em_alta"), dict):
            d["em_alta"] = {k: v for k, v in d["em_alta"].items() if k != "gerado"}
        return d
    # o em alta igual mas com 3 h ou mais: republica (o app so usa o em alta "em dia")
    alta_velha = bool(alta) and isinstance((antes or {}).get("em_alta"), dict) and \
        time.time() - ((antes or {})["em_alta"].get("gerado") or 0) > 3 * 3600
    if antes and sem_hora(antes) == sem_hora(pronto) and not alta_velha and not a.sempre:
        log("nada mudou desde o último pronto — não publica")
        return 0
    bin_mudou = a.sempre or not antes or antes.get("sha256") != sha
    if bin_mudou:
        with open(os.path.join(a.saida, "catalogo_pronto.bin"), "wb") as f:
            f.write(dados)
        open(os.path.join(a.saida, "MUDOU_BIN"), "w").write(sha)
    else:
        log("o catálogo é o mesmo — publica só o pronto.json (em alta / estrelas)")
    with open(os.path.join(a.saida, "pronto.json"), "w") as f:
        json.dump(pronto, f, ensure_ascii=False, separators=(",", ":"))
    open(marca, "w").write(sha)
    log("pronto em %.0f s" % (time.time() - t0))
    return 0


if __name__ == "__main__":
    sys.exit(main())
