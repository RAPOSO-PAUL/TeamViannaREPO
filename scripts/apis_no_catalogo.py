"""
FASE 3 — AS FONTES DAS APIS JA DENTRO DO CATALOGO PRONTO.

O app punha, em CADA aparelho e a CADA abertura, tres listas extras nos
titulos do catalogo (lendo ~6 MB de mapas e passando pelos ~40 mil titulos
tres vezes):

  • VIDARA      (MATRIX/vidara.json)                     — VidaraCodigos.aplicar
  • REDEMUVI    (MATRIX/redemuvi_filmes.txt e _series.txt) — XtreamRedeMuvi.aplicar
  • MGB AUTO    (MATRIX/mgeb_filmes.txt e mgeb_episodios.txt) — MgebNoCatalogo.aplicar

Aqui e o MESMO passo a passo, na MESMA ordem (Catalogo.usarDoRobo: vidara,
redemuvi, mgb), feito UMA vez pelo robo. O catalogo pronto ja sai com elas e
o aparelho nao baixa nem aplica esses mapas (so quando o robo esta fora).

Nada de conta/senha aqui: as fontes guardam so o tipo e o numero do video
(o app monta o endereco de verdade na hora do clique, como sempre).

Na duvida, NAO poe (o aparelho faz como antes):
  • vidara.json com link inteiro (o app reconhece o site pelo "sites_iguais"
    do JSON principal, que pode mudar) ou JSON quebrado;
  • mapa que nao veio / sem a linha "#gerado".
"""
import json
import re
import unicodedata

import montagem_catalogo as M
from montagem_catalogo import Fonte

INT_MIN, INT_MAX = M.INT_MIN, M.INT_MAX
LONG_MIN, LONG_MAX = M.LONG_MIN, M.LONG_MAX


def kt_int(s):
    """String.toIntOrNull (sem trim)"""
    if s is None:
        return None
    return M._to_int_kotlin(s)


def kt_long(s):
    if s is None or not re.fullmatch(r"[+-]?\d+", s):
        return None
    n = int(s)
    return n if LONG_MIN <= n <= LONG_MAX else None


def kt_trim(s):
    return s.strip()


def linhas_de(texto):
    """BufferedReader.lineSequence: \\n, \\r\\n ou \\r"""
    if not texto:
        return []
    ls = re.split(r"\r\n|\r|\n", texto)
    if ls and ls[-1] == "":
        ls.pop()
    return ls


def tem_cabecalho(texto):
    ls = linhas_de(texto)
    return bool(ls) and ls[0].startswith("#gerado")


def gerado_de(texto):
    ls = linhas_de(texto)
    if not ls or not ls[0].startswith("#gerado"):
        return None
    p = ls[0].split("\t")
    return kt_long(p[1].strip()) if len(p) > 1 else None


def _letra_ou_digito(c):
    cat = unicodedata.category(c)
    return cat.startswith("L") or cat == "Nd"


def _insere_antes_do_primeiro_embed(base, novas):
    i = next((k for k, f in enumerate(base) if f.eh_embed), -1)
    if i < 0:
        return base + novas
    return base[:i] + novas + base[i:]


def _iguais(a, b):
    if len(a) != len(b):
        return False
    for x, y in zip(a, b):
        if (x.nome, x.url, x.eh_torrent, x.temporada, x.episodio, x.eh_embed) != \
                (y.nome, y.url, y.eh_torrent, y.temporada, y.episodio, y.eh_embed):
            return False
    return True


# ===========================================================================
# REDEMUVI (XtreamRedeMuvi.aplicar)
# ===========================================================================
RDMV_HOST = "api.redemuvi.lat"
RDMV_MARCA = "#redemuvi"
_RX_RDMV = re.compile(r"/(movie|series|live)/([0-9]+)\.([A-Za-z0-9]{2,5})#redemuvi(?:-canal)?$")


def rdmv_eh(url):
    return url is not None and url.endswith(RDMV_MARCA) and _RX_RDMV.search(url) is not None


def _rdmv_ext(s):
    if s is None:
        return "mp4"
    t = s.strip().lstrip(".").lower()
    if 2 <= len(t) <= 5 and all(_letra_ou_digito(c) for c in t):
        return t
    return "mp4"


def _rdmv_marca(tipo, i, ext):
    return "https://%s/%s/%d.%s%s" % (RDMV_HOST, tipo, i, ext, RDMV_MARCA)


def _cada_linha(texto):
    for l in linhas_de(texto):
        if l and not l.startswith("#"):
            yield l.split("\t")


def _g(p, i):
    return p[i] if 0 <= i < len(p) else None


def aplicar_redemuvi(titulos, txt_filmes, txt_series):
    if not titulos:
        return 0, 0
    filmes_cat, series_cat = set(), set()
    for t in titulos:
        if t.tmdb_id > 0:
            (series_cat if t.serie else filmes_cat).add(t.tmdb_id)
    filmes, episodios = {}, {}
    for p in _cada_linha(txt_filmes):
        tmdb = kt_int(_g(p, 0).strip()) if _g(p, 0) is not None else None
        if tmdb is None or tmdb not in filmes_cat or tmdb in filmes:
            continue
        i = kt_long(_g(p, 1).strip()) if _g(p, 1) is not None else None
        if i is None or i <= 0:
            continue
        filmes[tmdb] = Fonte("REDEMUVI", _rdmv_marca("movie", i, _rdmv_ext(_g(p, 2))), False, None, None, True)
    vistos = set()
    for p in _cada_linha(txt_series):
        tmdb = kt_int(_g(p, 0).strip()) if _g(p, 0) is not None else None
        if tmdb is None or tmdb not in series_cat:
            continue
        te = kt_int(_g(p, 1).strip()) if _g(p, 1) is not None else None
        if te is None or te < 0:
            continue
        ep = kt_int(_g(p, 2).strip()) if _g(p, 2) is not None else None
        if ep is None or ep <= 0:
            continue
        i = kt_long(_g(p, 3).strip()) if _g(p, 3) is not None else None
        if i is None or i <= 0:
            continue
        k = (tmdb << 24) | (te << 12) | ep
        if k in vistos:
            continue
        vistos.add(k)
        episodios.setdefault(tmdb, []).append(
            Fonte("REDEMUVI", _rdmv_marca("series", i, _rdmv_ext(_g(p, 4))), False, te, ep, True))
    nf = ne = 0
    for t in titulos:
        antes = t.fontes
        sem = [f for f in antes if not rdmv_eh(f.url)]
        if not t.serie:
            novas = [filmes[t.tmdb_id]] if t.tmdb_id in filmes else []
        else:
            novas = list(episodios.get(t.tmdb_id, []))
        if not novas and len(sem) == len(antes):
            continue
        juntas = _insere_antes_do_primeiro_embed(sem, novas)
        if not _iguais(juntas, antes):
            t.fontes = juntas
        if t.serie:
            ne += len(novas)
        else:
            nf += len(novas)
    return nf, ne


# ===========================================================================
# MGB (MgebNoCatalogo.aplicar + XtreamMgeb.lerLinha/montar/lerEmbed)
# ===========================================================================
MGB_NOME = "MGB AUTO"
MGB_EMBED = "https://mgeb.lat/embed/"
_RX_EMBED_MGEB = re.compile(r"mgeb\.[a-z]{2,}/embed/([0-9]+)(?:/([0-9]+)/([0-9]+))?/?(?:[?#].*)?$", re.I)


def mgb_eh(f):
    return f.nome == MGB_NOME and f.url.startswith(MGB_EMBED)


def ler_embed_mgeb(url):
    m = _RX_EMBED_MGEB.search(url.strip())
    if not m:
        return None
    tmdb = kt_int(m.group(1))
    if tmdb is None:
        return None
    return tmdb, kt_int(m.group(2) or ""), kt_int(m.group(3) or "")


def filmes_da_conta_mgeb(texto):
    """XtreamMgeb.lerArquivo -> montar: os tmdb > 0 (as chaves de porTmdb)"""
    saida = set()
    for l in linhas_de(texto):
        if l.startswith("#"):
            continue
        p = l.split("\t")
        if len(p) >= 4:
            i = kt_long(p[1])
            if i is not None and i > 0:
                tm = kt_int(p[0]) or 0
                if tm > 0:
                    saida.add(tm)
    return saida


def episodios_de(texto):
    saida = []
    for parte in texto.split(","):
        s = parte.strip()
        if not s:
            continue
        traco = s.find("-")
        if traco > 0:
            a = kt_int(s[:traco].strip())
            b = kt_int(s[traco + 1:].strip())
            if a is None or b is None:
                continue
            if a < 1 or b < a or b - a > 2000:
                continue
            saida.extend(range(a, b + 1))
        else:
            n = kt_int(s)
            if n is not None and n > 0:
                saida.append(n)
    return saida


def _chave_mgb(t, e):
    return (t << 20) | e


def aplicar_mgeb(titulos, txt_filmes, txt_episodios):
    if not titulos:
        return 0, 0
    filmes_conta = filmes_da_conta_mgeb(txt_filmes)
    series_cat = {t.tmdb_id for t in titulos if t.serie and t.tmdb_id > 0}
    episodios = {}
    if series_cat:
        for l in linhas_de(txt_episodios):
            if not l or l.startswith("#"):
                continue
            p = l.split("\t")
            tmdb = kt_int(_g(p, 0).strip()) if _g(p, 0) is not None else None
            if tmdb is None or tmdb not in series_cat:
                continue
            te = kt_int(_g(p, 1).strip()) if _g(p, 1) is not None else None
            if te is None or te < 0:
                continue
            lista = episodios.setdefault(tmdb, [])
            for e in episodios_de(_g(p, 2) or ""):
                lista.append((te, e))
    nf = ne = 0
    for t in titulos:
        if t.tmdb_id <= 0:
            continue
        antes = t.fontes
        na_conta = (not t.serie) and t.tmdb_id in filmes_conta
        eps = episodios.get(t.tmdb_id, []) if t.serie else []
        if not na_conta and not eps and not any(mgb_eh(f) for f in antes):
            continue
        sem = [f for f in antes if not mgb_eh(f)]
        filme_ja_tem = False
        eps_ja_tem = set()
        for f in sem:
            if not f.eh_embed:
                continue
            m = ler_embed_mgeb(f.url)
            if m is None or m[0] != t.tmdb_id:
                continue
            if m[2] is None:
                filme_ja_tem = True
            else:
                te = m[1] if m[1] is not None else (f.temporada if f.temporada is not None else 0)
                eps_ja_tem.add(_chave_mgb(te, m[2]))
        novas = []
        if not t.serie:
            if na_conta and not filme_ja_tem:
                novas.append(Fonte(MGB_NOME, "%s%d" % (MGB_EMBED, t.tmdb_id), False, None, None, True))
        else:
            vistos = set()
            for te, e in eps:
                k = _chave_mgb(te, e)
                if k in eps_ja_tem or k in vistos:
                    continue
                vistos.add(k)
                novas.append(Fonte(MGB_NOME, "%s%d/%d/%d" % (MGB_EMBED, t.tmdb_id, te, e), False, te, e, True))
        juntas = sem if not novas else sem + novas
        if not _iguais(juntas, antes):
            t.fontes = juntas
        minhas = sum(1 for f in juntas if mgb_eh(f))
        if t.serie:
            ne += minhas
        else:
            nf += minhas
    return nf, ne


# ===========================================================================
# VIDARA (VidaraCodigos.ler + aplicar)
# ===========================================================================
VID_MARCA = "#vidara-json"
PLAYERS = ["vidara", "uqload", "lulu", "streamtape"]
CURTA = {"vidara": "vi", "uqload": "uq", "lulu": "lu", "streamtape": "st"}
ORDEM_PADRAO = ["vidara", "uqload", "lulu", "streamtape"]
# os dominios de sempre do app (Uqload.dominiosDeSempre / Lulu.DOMINIOS_DE_SEMPRE)
DOMINIOS_PADRAO = {
    "vidara": ["vidara.so", "vidara.to"],
    "uqload": ["uqload.vc", "uqload.co", "uqload.com"],
    "lulu": ["luluvido.com", "lulustream.com"],
    "streamtape": ["streamtape.com"],
}
_RX_CODIGO_SOLTO = re.compile(r"[A-Za-z0-9_-]{6,}")
_RX_CODIGO_XFS = re.compile(r"[A-Za-z0-9]{12}")
_RX_DOMINIO = re.compile(r"[a-z0-9]([a-z0-9-]*[a-z0-9])?(\.[a-z0-9]([a-z0-9-]*[a-z0-9])?)+")
# so codigo solto: o resto (link inteiro) depende do "sites_iguais" do aparelho
_RX_SO_CODIGO = re.compile(r"[A-Za-z0-9_-]*")


class _Duvida(Exception):
    pass


class Vidara:
    def __init__(self):
        self.ordem = list(ORDEM_PADRAO)
        self.dominios_json = {}
        self.filmes = {}
        self.episodios = {}          # tmdb -> JHashMap (temporada, episodio) -> [entrada]
        self.posicao = 0
        self.quantos = 0

    # --- leitura ---------------------------------------------------------
    def ler(self, texto):
        """False = nao e o arquivo certo; _Duvida = nao da para fazer igual ao app"""
        t = texto.strip()
        if t.startswith("﻿"):
            t = t[1:]
        try:
            j = M.como_json(json.loads(t))
        except Exception:
            return False
        if not isinstance(j, dict):
            return False
        self.ordem = self._ler_ordem(j.get("_ordem_dos_players"))
        dom = j.get("_dominios")
        self.dominios_json = self._ler_dominios(dom if isinstance(dom, dict) else None)
        f, s, n = {}, {}, 0
        for k in list(j.keys()):
            if k.startswith("_"):
                continue
            partes = k.strip().lower().split(":")
            tipo = partes[0] if partes else None
            tmdb = kt_int(partes[1].strip()) if len(partes) > 1 else None
            if tmdb is None:
                continue
            entradas = self._entradas_de(j[k])
            if not entradas:
                continue
            if tipo in ("filme", "movie", "f"):
                f.setdefault(tmdb, []).extend(entradas)
                n += len(entradas)
            elif tipo in ("serie", "série", "tv", "s"):
                te = kt_int(partes[2].strip()) if len(partes) > 2 else None
                if te is None:
                    continue
                ep = kt_int(partes[3].strip()) if len(partes) > 3 else None
                if ep is None:
                    continue
                s.setdefault(tmdb, JHashMap()).get_or_put((te, ep), list).extend(entradas)
                n += len(entradas)
        self.filmes, self.episodios = f, s
        p = self._ler_posicao(j.get("_ordem"))
        self.posicao = p if p is not None else 0
        self.quantos = n
        return True

    def _ler_ordem(self, v):
        if isinstance(v, list):
            pedida = [(M.to_str(x) if x is not None else "").strip().lower() for x in v]
        elif isinstance(v, str):
            pedida = [x.strip().lower() for x in re.split(r"[,> ]", v)]
            pedida = [x for x in pedida if x]
        else:
            pedida = []
        vistos, saida = set(), []
        for x in pedida:
            if x in PLAYERS and x not in vistos:
                vistos.add(x)
                saida.append(x)
        return saida + [x for x in ORDEM_PADRAO if x not in saida]

    def _ler_dominios(self, o):
        if o is None:
            return {}
        m = {}
        for player in PLAYERS:
            if player not in o:
                continue
            v = o[player]
            if isinstance(v, list):
                brutos = [M.to_str(x) if x is not None else "" for x in v]
            elif isinstance(v, str):
                brutos = re.split(r"[, ]", v)
            else:
                brutos = []
            limpos = []
            for b in brutos:
                d = self._limpar_dominio(b)
                if d is not None and d not in limpos:
                    limpos.append(d)
            if limpos:
                m[player] = limpos
        return m

    @staticmethod
    def _limpar_dominio(s):
        d = s.strip().lower()
        # removePrefix("https://").removePrefix("http://"): os dois, nessa ordem
        if d.startswith("https://"):
            d = d[len("https://"):]
        if d.startswith("http://"):
            d = d[len("http://"):]
        d = d.split("/", 1)[0].split("?", 1)[0].split(":", 1)[0].strip(".")
        return d if _RX_DOMINIO.fullmatch(d) else None

    def dominios(self, player):
        d = self.dominios_json.get(player)
        return d if d else DOMINIOS_PADRAO.get(player, [])

    @staticmethod
    def _ler_posicao(v):
        if v is None:
            return None
        t = M.to_str(v).strip().lower()
        if t.startswith("player"):
            t = t[len("player"):]
        if t.startswith("#"):
            t = t[1:]
        t = t.strip()
        if not t or t == "null":
            return None
        n = kt_int(t)
        if n is not None:
            return max(0, min(50, n))
        return {
            "primeiro": 1, "primeira": 1, "1o": 1, "1º": 1,
            "segundo": 2, "segunda": 2, "2o": 2, "2º": 2,
            "terceiro": 3, "terceira": 3, "3o": 3, "3º": 3,
            "quarto": 4, "quarta": 4, "4o": 4, "4º": 4,
            "quinto": 5, "quinta": 5, "5o": 5, "5º": 5,
            "ultimo": 0, "último": 0, "ultima": 0, "última": 0, "fim": 0,
        }.get(t)

    @staticmethod
    def _so_codigo(bruto):
        if not _RX_SO_CODIGO.fullmatch(bruto.strip()):
            raise _Duvida(bruto[:60])

    def _codigo_do(self, player, bruto):
        b = bruto.strip()
        if not b:
            return None
        self._so_codigo(b)
        if player in ("vidara", "streamtape"):
            return b if _RX_CODIGO_SOLTO.fullmatch(b) else None
        if player in ("uqload", "lulu"):
            return b.lower() if _RX_CODIGO_XFS.fullmatch(b) else None
        return None

    def _entrada(self, brutos, nome):
        codigos = {}
        for p in PLAYERS:
            if p in brutos:
                c = self._codigo_do(p, brutos[p])
                if c is not None:
                    codigos[p] = c
        if not codigos:
            return None
        quem = " + ".join(p.upper() for p in self.ordem if p in codigos)
        n = nome.strip().upper() if nome is not None else None
        if not n:
            n = None
        return {"codigos": codigos, "nome": quem if n is None else "%s (%s)" % (n, quem), "posicao": None}

    def _entradas_de(self, v):
        if isinstance(v, str):
            self._so_codigo(v)          # link inteiro: o app usa o "sites_iguais"
            e = self._entrada({"vidara": v}, None)
            return [e] if e else []
        if isinstance(v, list):
            saida = []
            for x in v:
                saida.extend(self._entradas_de(x))
            return saida
        if isinstance(v, dict):
            nome = M.opt_string(v, "nome")
            if not nome.strip():
                nome = M.opt_string(v, "name")
            nome = nome if nome.strip() else None
            brutos = {}

            def campo(*nomes):
                for k in nomes:
                    s = M.opt_string(v, k).strip()
                    if s:
                        return s
                return None
            for player, nomes in (("vidara", ("vidara", "codigo", "code")), ("uqload", ("uqload", "uq")),
                                  ("lulu", ("lulu", "lulustream", "lu")), ("streamtape", ("streamtape", "st"))):
                c = campo(*nomes)
                if c is not None:
                    brutos[player] = c
            u = campo("url")
            if u is not None:
                self._so_codigo(u)
                if "vidara" not in brutos:
                    brutos["vidara"] = u
            pv = v.get("posicao")
            if pv is None:
                pv = v.get("ordem")
            pos = self._ler_posicao(pv)
            e = self._entrada(brutos, nome)
            if e is None:
                return []
            if pos is not None:
                e = dict(e, posicao=pos)
            return [e]
        return []

    # --- as fontes -------------------------------------------------------
    def _pagina(self, player, c):
        for d in self.dominios(player):
            if player == "vidara":
                return "https://%s/v/%s" % (d, c)
            if player == "uqload":
                return "https://%s/embed-%s.html" % (d, c)
            if player == "lulu":
                return "https://%s/e/%s" % (d, c)
            if player == "streamtape":
                return "https://%s/e/%s" % (d, c)
        return None

    def _fonte(self, e, te, ep):
        base = None
        for p in self.ordem:
            if p in e["codigos"]:
                base = self._pagina(p, e["codigos"][p])
                if base is not None:
                    break
        if base is None:
            base = "https://vidara.so/v/%s" % next(iter(e["codigos"].values()))
        partes = ["&%s=%s" % (CURTA[p], e["codigos"][p]) for p in PLAYERS if p in e["codigos"]]
        if e["posicao"] is not None:
            partes.append("&pos=%d" % e["posicao"])
        return Fonte(e["nome"], base + VID_MARCA + "".join(partes), False, te, ep, True)

    _RX_POS = re.compile(r"[&;]pos=([0-9]+)")

    def _posicao_de(self, url):
        if VID_MARCA not in url:
            return None
        m = self._RX_POS.search(url.split(VID_MARCA, 1)[1])
        n = kt_int(m.group(1)) if m else None
        return n if n is not None else self.posicao

    def aplicar(self, titulos):
        if not titulos:
            return
        na_frente = self.posicao > 0
        for t in titulos:
            antes = t.fontes
            sem = [f for f in antes if VID_MARCA not in f.url]
            if not t.serie:
                novas = [self._fonte(e, None, None) for e in self.filmes.get(t.tmdb_id, [])]
            else:
                novas = []
                mapa = self.episodios.get(t.tmdb_id)
                if mapa is not None:
                    for (te, ep), lista in mapa.items():
                        novas.extend(self._fonte(e, te, ep) for e in lista)
            if not novas and len(sem) == len(antes):
                continue
            if na_frente or any((self._posicao_de(f.url) or 0) > 0 for f in novas):
                juntas = _insere_antes_do_primeiro_embed(sem, novas)
            else:
                juntas = sem + novas
            if not _iguais(juntas, antes):
                t.fontes = juntas


# ---------------------------------------------------------------------------
# a ordem do java.util.HashMap (as temporadas/episodios do vidara.json)
# ---------------------------------------------------------------------------
def _i32(n):
    n &= 0xFFFFFFFF
    return n - (1 << 32) if n & 0x80000000 else n


def _hash_par(par):
    """Pair(Int, Int).hashCode() -> HashMap.hash()"""
    h = _i32(31 * par[0] + par[1])
    u = h & 0xFFFFFFFF
    return u ^ (u >> 16)


class JHashMap:
    """o suficiente do HashMap do Java para andar na mesma ordem"""

    def __init__(self):
        self._d = {}

    def get_or_put(self, k, fazer):
        if k not in self._d:
            self._d[k] = fazer()
        return self._d[k]

    def items(self):
        n = len(self._d)
        cap = 16
        while n > cap * 3 // 4:
            cap *= 2
        ordem = sorted(enumerate(self._d.items()), key=lambda x: (_hash_par(x[1][0]) & (cap - 1), x[0]))
        return [kv for _, kv in ordem]


# ===========================================================================
# TUDO (a ordem do app)
# ===========================================================================
def aplicar_tudo(titulos, ler, log=print):
    """
    ler(nome) -> texto do arquivo do MATRIX (ou None). Devolve o que foi posto
    {"vidara": bool, "redemuvi": bool, "mgeb": bool, "mapas": {...}}.
    """
    feito = {"vidara": False, "redemuvi": False, "mgeb": False, "mapas": {}}
    # 1) VIDARA
    tv = ler("vidara.json")
    if tv is not None:
        v = Vidara()
        try:
            if v.ler(tv):
                v.aplicar(titulos)
                feito["vidara"] = True
                log("APIs: vidara.json — %d código(s) no catálogo" % v.quantos)
            else:
                log("APIs: vidara.json inválido — fica com o aparelho")
        except _Duvida as e:
            log("APIs: vidara.json tem link inteiro (%s) — fica com o aparelho" % e)
    # 2) REDEMUVI
    tf, ts = ler("redemuvi_filmes.txt"), ler("redemuvi_series.txt")
    if tf is not None and ts is not None and tem_cabecalho(tf) and tem_cabecalho(ts):
        nf, ne = aplicar_redemuvi(titulos, tf, ts)
        feito["redemuvi"] = True
        feito["mapas"]["redemuvi_filmes.txt"] = gerado_de(tf)
        feito["mapas"]["redemuvi_series.txt"] = gerado_de(ts)
        log("APIs: REDEMUVI — %d filme(s), %d episódio(s)" % (nf, ne))
    else:
        log("APIs: mapa do REDEMUVI não veio — fica com o aparelho")
    # 3) MGB
    mf, me = ler("mgeb_filmes.txt"), ler("mgeb_episodios.txt")
    if mf is not None and me is not None and tem_cabecalho(mf) and tem_cabecalho(me):
        nf, ne = aplicar_mgeb(titulos, mf, me)
        feito["mgeb"] = True
        feito["mapas"]["mgeb_filmes.txt"] = gerado_de(mf)
        feito["mapas"]["mgeb_episodios.txt"] = gerado_de(me)
        log("APIs: MGB — %d filme(s), %d episódio(s)" % (nf, ne))
    else:
        log("APIs: mapa do MGB não veio — fica com o aparelho")
    return feito
