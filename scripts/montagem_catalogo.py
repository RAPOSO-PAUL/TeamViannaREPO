#!/usr/bin/env python3
"""
A MONTAGEM DO CATALOGO — a MESMA regra do app (Catalogo.kt), em Python.

Usado pelo robo do catalogo pronto (scripts/catalogo_pronto.py). Cada
funcao aqui e a copia, passo a passo, da funcao de mesmo nome do app
(guardar, coletarFontes, percorrerNo...). O robo foi conferido titulo a
titulo contra o codigo do proprio app: mesma lista, mesma ordem, mesmas
fontes. MUDOU A REGRA NO APP? Mude aqui tambem (e confira de novo).

Tambem copia o comportamento do org.json do Android (optString, optInt...),
que o app usa para ler cada titulo.
"""
import re
import unicodedata

# ---------------------------------------------------------------------------
# o org.json do Android
# ---------------------------------------------------------------------------
class _Nulo:
    """JSONObject.NULL"""
    def __repr__(self):
        return "null"


NULO = _Nulo()
INT_MIN, INT_MAX = -2 ** 31, 2 ** 31 - 1
LONG_MIN, LONG_MAX = -2 ** 63, 2 ** 63 - 1


def _java_double(d):
    """Double.toString do Java (o que o optString devolve para um numero decimal)"""
    import math
    from decimal import Decimal
    if d != d:
        return "NaN"
    if math.isinf(d):
        return "Infinity" if d > 0 else "-Infinity"
    if d == 0:
        return "-0.0" if math.copysign(1, d) < 0 else "0.0"
    sinal = "-" if d < 0 else ""
    dec = Decimal(repr(abs(d))).normalize()
    _, digitos, exp = dec.as_tuple()
    digitos = "".join(map(str, digitos))
    e10 = len(digitos) - 1 + exp
    if 1e-3 <= abs(d) < 1e7:
        t = format(dec, "f")
        if "." not in t:
            t += ".0"
        return sinal + t
    return sinal + digitos[0] + "." + (digitos[1:] or "0") + "E" + str(e10)


def _java_long_para_int(n):
    """Long.toInt() / Number.intValue(): corta em 32 bits"""
    return ((n + 2 ** 31) % 2 ** 32) - 2 ** 31


def _numero_json(v):
    """JSONObject.numberToString"""
    if isinstance(v, float):
        if v == 0 and str(v).startswith("-"):
            return "-0"
        if v == v and abs(v) < 2 ** 63 and v == int(v):
            return str(int(v))
        return _java_double(v)
    return str(v)


def _citar(t):
    """JSONStringer do Android: escapa \" \\ / e os de controle"""
    out = ['"']
    for c in t:
        if c in '"\\/':
            out.append("\\" + c)
        elif c == "\t":
            out.append("\\t")
        elif c == "\b":
            out.append("\\b")
        elif c == "\n":
            out.append("\\n")
        elif c == "\r":
            out.append("\\r")
        elif c == "\f":
            out.append("\\f")
        elif ord(c) <= 0x1F:
            out.append("\\u%04x" % ord(c))
        else:
            out.append(c)
    out.append('"')
    return "".join(out)


def _json_texto(v):
    """JSONObject/JSONArray.toString() do Android"""
    if v is None or v is NULO:
        return "null"
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, str):
        return _citar(v)
    if isinstance(v, (int, float)):
        return _numero_json(v)
    if isinstance(v, dict):
        return "{" + ",".join(_citar(k) + ":" + _json_texto(x) for k, x in v.items()) + "}"
    if isinstance(v, list):
        return "[" + ",".join(_json_texto(x) for x in v) + "]"
    return _citar(str(v))


def to_str(v):
    """JSON.toString(Object) do Android (o miolo do optString)"""
    if v is None:
        return None
    if isinstance(v, str):
        return v
    if v is NULO:
        return "null"
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, int):
        return str(v)
    if isinstance(v, float):
        return _java_double(v)
    return _json_texto(v)


def opt_string(o, k, padrao=""):
    r = to_str(o.get(k))
    return r if r is not None else padrao


def _parse_double_java(s):
    t = s.strip()
    if not re.fullmatch(r"[+-]?(NaN|Infinity|((\d+\.?\d*|\.\d+)([eE][+-]?\d+)?))[fFdD]?", t):
        raise ValueError
    t = t.rstrip("fFdD")
    return float(t.replace("Infinity", "inf"))


def opt_int(o, k, padrao=0):
    v = o.get(k)
    if isinstance(v, bool):
        return padrao
    if isinstance(v, int):
        return _java_long_para_int(v) if not (INT_MIN <= v <= INT_MAX) else v
    if isinstance(v, float):
        if v != v:
            return 0
        if v >= 2 ** 31:
            return INT_MAX
        if v < -2 ** 31:
            return INT_MIN
        return int(v)
    if isinstance(v, str):
        try:
            d = _parse_double_java(v)
        except ValueError:
            return padrao
        if d != d:
            return 0
        if d >= 2 ** 31:
            return INT_MAX
        if d < -2 ** 31:
            return INT_MIN
        return int(d)
    return padrao


def opt_boolean(o, k, padrao=False):
    v = o.get(k)
    if isinstance(v, bool):
        return v
    if isinstance(v, str):
        if v.lower() == "true":
            return True
        if v.lower() == "false":
            return False
    return padrao


def opt(o, k):
    return o.get(k)


def has(o, k):
    return k in o


def arr_opt_string(a, i, padrao=""):
    v = a[i] if 0 <= i < len(a) else None
    r = to_str(v)
    return r if r is not None else padrao


def como_json(v):
    """lerComoJson do app: null dentro de objeto/lista vira NULL; numero grande vira decimal"""
    if v is None:
        return None
    if isinstance(v, dict):
        return {k: (como_json(x) if x is not None else NULO) for k, x in v.items()}
    if isinstance(v, list):
        return [(como_json(x) if x is not None else NULO) for x in v]
    if isinstance(v, bool):
        return v
    if isinstance(v, int):
        return v if LONG_MIN <= v <= LONG_MAX else float(v)
    return v


# ---------------------------------------------------------------------------
# textos (semAcento, chaveStreaming...)
# ---------------------------------------------------------------------------
def sem_acento(s):
    return "".join(c for c in unicodedata.normalize("NFD", s) if not unicodedata.category(c).startswith("M"))


def lower(s):
    return s.lower()


_NAO_ALFANUM = re.compile(r"[^a-z0-9]")


def chave_streaming(nome):
    return _NAO_ALFANUM.sub("", lower(sem_acento(nome)).replace("+", "plus"))


def distinct_by(lista, chave):
    vistos = set()
    saida = []
    for x in lista:
        k = chave(x)
        if k in vistos:
            continue
        vistos.add(k)
        saida.append(x)
    return saida


# ---------------------------------------------------------------------------
# o catalogo
# ---------------------------------------------------------------------------
URL = "https://raw.githubusercontent.com/RAPOSO-PAUL/TeamViannaREPO/refs/heads/main/MATRIX/catalog.example.json"
PROFUNDIDADE_MAX = 12
MAX_FONTES_POR_TITULO = 5000
MARCA_QUADRO = "iframe:"
LISTAS_EM_FLUXO = {"movies", "filmes", "shows", "series", "titulos", "titles",
                   "items", "itens", "lista", "list", "catalogo", "catalog", "animes", "novelas"}

CHAVES_SITES_IGUAIS = ["sites_iguais", "sitesIguais", "embeds_iguais", "dominios_iguais"]
CHAVES_FONTES_IGNORADAS = ["fontes_ignoradas", "fontesIgnoradas", "servidores_ignorados"]
CHAVES_PLACAR = ["ordem_inicial", "ordemInicial", "ordem_do_player1"]
CHAVES_LEGENDAS = {"legendas_online", "legendasonline", "legendas_internet", "legendas_api"}


def _eh_chave(lista, c):
    return any(x.lower() == c.lower() for x in lista)


class Fonte:
    __slots__ = ("nome", "url", "eh_torrent", "temporada", "episodio", "eh_embed")

    def __init__(self, nome, url, eh_torrent, temporada=None, episodio=None, eh_embed=False):
        self.nome = nome
        self.url = url
        self.eh_torrent = eh_torrent
        self.temporada = temporada
        self.episodio = episodio
        self.eh_embed = eh_embed


class Titulo:
    def __init__(self, tmdb_id, nome, serie, fontes, youtube=None, colecao=None, kids=None,
                 adicionado_em=None, detalhe=None, streamings=None, anime=False):
        self.tmdb_id = tmdb_id
        self.nome = nome
        self.serie = serie
        self.fontes = fontes
        self.youtube = youtube
        self.colecao = colecao
        self.kids = kids or []
        self.adicionado_em = adicionado_em
        self.detalhe = detalhe
        self.streamings = streamings or []
        self.anime = anime
        self.nome_original = None
        self.capa = None
        self.fundo = None
        self.ano = None
        self.lancamento = None
        self.nota = None
        self.generos = []
        self.redes = []
        self.tem_ficha = False


def normalizar_endereco(u):
    t = (u or "").strip()
    return "https:" + t if t.startswith("//") else t


_RX_IFRAME = re.compile(r"""<iframe[^>]*?[\s"']src\s*=\s*["']?([^"'\s>]+)""", re.I | re.S)


def endereco_de_iframe(bruto):
    t = (bruto or "").strip()
    if not t:
        return None
    if "<iframe" in t.lower():
        m = _RX_IFRAME.search(t)
        if not m:
            return None
        t = m.group(1).strip().strip("\"'")
    t = t.replace("&amp;", "&").strip()
    if t.startswith("//"):
        t = "https:" + t
    return MARCA_QUADRO + t if t.lower().startswith("http") else None


def itens_de(v):
    if v is None:
        return []
    if isinstance(v, list):
        return list(v)
    return [v]


_URI_RUIM = re.compile(r"[\s\"<>\\^`{|}\x00-\x1f\x7f]")


def resolver(base, relativo):
    """URI(base).resolve(r) do Java (texto com espaco etc. = erro = null)"""
    r = relativo.strip()
    if not r:
        return None
    if r.startswith("http://") or r.startswith("https://"):
        return r
    if _URI_RUIM.search(base) or _URI_RUIM.search(r):
        return None
    from urllib.parse import urljoin
    try:
        return urljoin(base, r)
    except Exception:
        return None


def parece_json(s):
    v = s.strip().split("?")[0].split("#")[0]
    if not v.lower().endswith(".json"):
        return False
    if v.lower().startswith("magnet:"):
        return False
    return True


def dica_da_chave(chave):
    c = lower(chave)
    if "serie" in c or "série" in c or "show" in c or "novela" in c or c == "tv" or "temporada" in c:
        return True
    if "filme" in c or "movie" in c:
        return False
    return None


def texto(o, *chaves):
    for c in chaves:
        v = opt_string(o, c, "").strip()
        if v and v != "null":
            return v
    return None


def eh_titulo(o):
    if opt_int(o, "tmdb_id", 0) > 0 or opt_int(o, "tmdbId", 0) > 0 or opt_int(o, "id", 0) > 0:
        return True
    tem_nome = texto(o, "title", "name", "titulo", "nome") is not None
    tem_fonte = (texto(o, "magnet", "stream_url", "url", "link", "file", "src", "embed", "iframe", "quadro") is not None
                 or isinstance(o.get("sources"), list) or isinstance(o.get("episodes"), list)
                 or isinstance(o.get("fontes"), list) or isinstance(o.get("iframes"), list))
    return tem_nome and tem_fonte


_SEP_LISTA = re.compile(r",|;| / ")


def lista_de_textos(o, *chaves):
    for c in chaves:
        v = o.get(c)
        if isinstance(v, list):
            bruto = [arr_opt_string(v, i, "") for i in range(len(v))]
        elif isinstance(v, str):
            bruto = _SEP_LISTA.split(v)
        else:
            bruto = []
        limpo = [x.strip() for x in bruto]
        limpo = [x for x in limpo if x and x != "null"]
        limpo = distinct_by(limpo, lambda x: lower(sem_acento(x)))
        if limpo:
            return limpo
    return []


def chave_fonte(f):
    return "%s|%s|%s|%s" % (f.url, f.temporada if f.temporada is not None else -1,
                            f.episodio if f.episodio is not None else -1, f.nome)


_RX_SE = re.compile(r"s\s?(\d{1,2})\s?[._ -]?\s?e\s?(\d{1,3})", re.I | re.A)
_RX_X = re.compile(r"\b(\d{1,2})\s?x\s?(\d{1,3})\b", re.I | re.A)
_RX_TE = re.compile(r"t\s?(\d{1,2})\s?e\s?(\d{1,3})", re.I | re.A)


def extrair_temporada_episodio(t):
    if not t.strip():
        return None
    for rx in (_RX_SE, _RX_TE, _RX_X):
        m = rx.search(t)
        if not m:
            continue
        return int(m.group(1)), int(m.group(2))
    return None


def _take_utf16(s, n):
    """String.take(n) do Kotlin conta em UTF-16"""
    if len(s) <= n // 2:
        return s
    out = []
    conta = 0
    for c in s:
        u = 2 if ord(c) > 0xFFFF else 1
        if conta + u > n:
            if u == 2 and conta + 1 == n:
                out.append(c.encode("utf-16-le")[:2].decode("utf-16-le", "surrogatepass"))
            break
        out.append(c)
        conta += u
    return "".join(out)


def montar_rotulo(nome, herdado, temp, ep):
    partes = []
    if temp is not None and ep is not None:
        partes.append("T%02dE%02d" % (temp, ep))
    elif temp is not None:
        partes.append("Temporada %d" % temp)
    elif ep is not None:
        partes.append("Episodio %d" % ep)
    if nome and nome.strip() and nome not in partes:
        partes.append(nome)
    if not partes and herdado.strip():
        partes.append(herdado)
    return _take_utf16(" · ".join(partes), 70)


def _to_int_kotlin(s):
    """String.toIntOrNull do Kotlin"""
    if not re.fullmatch(r"[+-]?\d+", s):
        return None
    n = int(s)
    return n if INT_MIN <= n <= INT_MAX else None


def numero(o, *chaves):
    for c in chaves:
        if c not in o:
            continue
        v = o.get(c)
        n = None
        if isinstance(v, bool):
            n = None
        elif isinstance(v, int):
            n = _java_long_para_int(v) if not (INT_MIN <= v <= INT_MAX) else v
        elif isinstance(v, float):
            n = int(v) if v == v and -2 ** 31 <= v < 2 ** 31 else (INT_MAX if v == v and v > 0 else (INT_MIN if v == v else 0))
        elif isinstance(v, str):
            n = _to_int_kotlin(v)
        if n is not None and n >= 0:
            return n
    return None


def coletar_fontes(no, rotulo, temp_herdada, ep_herdado, destino, profundidade, usar_nome=True):
    if profundidade > 6 or len(destino) > MAX_FONTES_POR_TITULO:
        return
    if isinstance(no, list):
        for item in no:
            coletar_fontes(item, rotulo, temp_herdada, ep_herdado, destino, profundidade + 1, usar_nome)
        return
    if not isinstance(no, dict):
        return
    temp = numero(no, "season", "temporada", "season_number")
    if temp is None:
        temp = temp_herdada
    ep = numero(no, "episode", "episodio", "episode_number")
    if ep is None:
        ep = ep_herdado

    nome_aqui = texto(no, "name", "nome", "title", "titulo", "label", "qualidade", "quality")
    if temp is None or ep is None:
        achado = extrair_temporada_episodio(nome_aqui or "") or extrair_temporada_episodio(rotulo)
        if achado is not None:
            if temp is None:
                temp = achado[0]
            if ep is None:
                ep = achado[1]

    rotulo_aqui = montar_rotulo(nome_aqui, rotulo, temp, ep) if usar_nome else rotulo

    for chave in ("embeds", "embed", "players"):
        arr = no.get(chave)
        if not isinstance(arr, list):
            continue
        for k, item in enumerate(arr):
            if isinstance(item, str):
                bruto_quadro = item
            elif isinstance(item, dict):
                bruto_quadro = texto(item, "embed", "iframe", "url", "html", "code") or ""
            else:
                bruto_quadro = ""
            if "<iframe" in bruto_quadro.lower():
                alvo = endereco_de_iframe(bruto_quadro)
                if alvo is not None:
                    nome_dado = texto(item, "name", "nome", "label") if isinstance(item, dict) else None
                    destino.append(Fonte(nome_dado or (rotulo_aqui if rotulo_aqui.strip() else "Iframe %d" % (k + 1)),
                                         alvo, False, temp, ep, True))
                continue
            if isinstance(item, str):
                url = item
            elif isinstance(item, dict):
                url = opt_string(item, "embed")
                if not url.strip():
                    url = opt_string(item, "url")
            else:
                url = ""
            url = normalizar_endereco(url)
            rot = opt_string(item, "name") if isinstance(item, dict) else ""
            if url.startswith("http"):
                destino.append(Fonte(rot if rot.strip() else "Embed %d" % (k + 1), url, False, temp, ep, True))

    embed = texto(no, "embed", "embed_url", "player")
    if embed is not None:
        embed = normalizar_endereco(embed)
        if not embed.startswith("http"):
            embed = None
    if embed is not None:
        destino.append(Fonte(rotulo_aqui if rotulo_aqui.strip() else "Embed", embed, False, temp, ep, True))

    for chave in ("iframe", "iframes", "quadro", "quadros"):
        itens = itens_de(no.get(chave))
        for k, item in enumerate(itens):
            if isinstance(item, str):
                bruto = item
            elif isinstance(item, dict):
                bruto = texto(item, "iframe", "embed", "url", "src", "html", "code") or ""
            else:
                bruto = ""
            alvo = endereco_de_iframe(bruto)
            if alvo is not None:
                nome_dado = texto(item, "name", "nome", "label") if isinstance(item, dict) else None
                if nome_dado is None:
                    nome_dado = rotulo_aqui if rotulo_aqui.strip() else ("Iframe" if len(itens) == 1 else "Iframe %d" % (k + 1))
                destino.append(Fonte(nome_dado, alvo, False, temp, ep, True))

    for chave in ("embed", "embeds", "player", "players"):
        if chave != "player" and isinstance(no.get(chave), list):
            continue
        for k, item in enumerate(itens_de(no.get(chave))):
            if isinstance(item, str):
                bruto = item
            elif isinstance(item, dict):
                bruto = texto(item, "embed", "iframe", "url", "html", "code") or ""
            else:
                bruto = ""
            if "<iframe" in bruto.lower():
                alvo = endereco_de_iframe(bruto)
                if alvo is not None:
                    nome_dado = texto(item, "name", "nome", "label") if isinstance(item, dict) else None
                    destino.append(Fonte(nome_dado or (rotulo_aqui if rotulo_aqui.strip() else "Iframe %d" % (k + 1)),
                                         alvo, False, temp, ep, True))

    magnet = texto(no, "magnet", "torrent", "magnet_url")
    if magnet is not None:
        destino.append(Fonte(rotulo_aqui if rotulo_aqui.strip() else "P2P", magnet, True, temp, ep))

    direto = texto(no, "stream_url", "url", "link", "file", "src")
    if direto is not None and (parece_json(direto) or not direto.startswith("http")):
        direto = None
    if direto is not None:
        destino.append(Fonte(rotulo_aqui if rotulo_aqui.strip() else "Direto", direto,
                             direto.startswith("magnet:") or direto.lower().endswith(".torrent"), temp, ep))

    for chave in ("sources", "fontes", "links", "seasons", "temporadas",
                  "episodes", "episodios", "episódios", "itens", "items"):
        v = no.get(chave)
        if v is not None:
            coletar_fontes(v, rotulo_aqui, temp, ep, destino, profundidade + 1)


def ler_fontes(o):
    fontes = []
    coletar_fontes(o, "", None, None, fontes, 0, usar_nome=False)
    return distinct_by(fontes, chave_fonte)


# ---------------------------------------------------------------------------
# Novelas / CapasDoTema / PosterEmAlta (o que o app anota durante a leitura)
# ---------------------------------------------------------------------------
class Novelas:
    def __init__(self):
        self.enderecos = set()
        self.lidos = []
        self.lidos_set = set()
        self.apareceu_chave = False

    def anotar_endereco(self, e):
        self.apareceu_chave = True
        if e is not None and e.strip():
            self.enderecos.add(e.strip())

    def eh_arquivo(self, base):
        return bool(self.enderecos) and base.strip() in self.enderecos

    def anotar_titulo(self, i):
        if i > 0 and i not in self.lidos_set:
            self.lidos_set.add(i)
            self.lidos.append(i)

    def resultado(self):
        """os ids novos; [] = nenhuma novela; None = nao mexer nas de antes"""
        if self.lidos:
            return sorted(self.lidos_set)
        if not self.apareceu_chave:
            return []
        return None


_APELIDOS_CAPA = {
    "anima": "animacao", "animacao": "animacao", "animacoes": "animacao", "desenho": "animacao",
    "desenhos": "animacao", "familia": "familia", "familias": "familia",
    "classico": "classicos", "classicos": "classicos", "romance": "romance", "romances": "romance",
    "todos": "todos", "tudo": "todos",
}


def _normalizar_capa(s):
    t = unicodedata.normalize("NFD", lower(s.strip()))
    t = "".join(c for c in t if not unicodedata.category(c).startswith("M"))
    return re.sub(r"[\s_]+", "-", t, flags=re.A)


def _ler_marca(s):
    t = _normalizar_capa(s)
    if t.startswith("capa-"):
        t = t[len("capa-"):]
    i = t.find("-")
    if i <= 0 or i == len(t) - 1:
        return None
    grupo = _APELIDOS_CAPA.get(t[:i])
    if grupo is None:
        return None
    return grupo, t[i + 1:]


class CapasDoTema:
    def __init__(self):
        self.coletando = {}

    def anotar(self, lista, serie, tmdb, data):
        if tmdb <= 0:
            return
        d = data or ""
        for bruta in lista:
            m = _ler_marca(bruta)
            if m is None:
                continue
            k = "%s|%s" % m
            antes = self.coletando.get(k)
            if antes is None or d > antes[2]:
                self.coletando[k] = (serie, tmdb, d)

    def resultado(self):
        return {k: ("s" if v[0] else "f") + str(v[1]) for k, v in self.coletando.items()}


class PosterEmAlta:
    def __init__(self):
        self.coletando = {}

    def anotar(self, serie, tmdb, valor):
        v = valor.strip() if valor is not None else None
        if tmdb <= 0 or not v:
            return
        self.coletando[("s" if serie else "f") + str(tmdb)] = v

    def resultado(self):
        return dict(self.coletando)


# ---------------------------------------------------------------------------
# a leitura (percorrerArquivo / percorrerFluxo / percorrerNo / guardar)
# ---------------------------------------------------------------------------
class Montagem:
    def __init__(self, ler_arquivo):
        """ler_arquivo(endereco) -> o objeto JSON do arquivo (dict/list/...) ou None (falhou)"""
        self.ler_arquivo = ler_arquivo
        self.achados = {}
        self.visitados = set()
        self.visitados_ordem = []
        self.adiados = None
        self.marcas_pendentes = set()
        self.novelas = Novelas()
        self.capas = CapasDoTema()
        self.poster = PosterEmAlta()
        self.endereco_metadados = None
        self.erros = []
        # (fase 2) o atores.json das GRANDES ESTRELAS (Estrelas.definirFonte: o primeiro que aparecer)
        self.fonte_estrelas = None
        self.base_estrelas = None

    # ---- carregar ----
    def carregar(self):
        self.percorrer_arquivo(URL, None, 0)
        for k in self.marcas_pendentes:
            t = self.achados.get(k)
            if t is not None:
                t.anime = True
        self.marcas_pendentes.clear()
        return mais_novos_primeiro(list(self.achados.values()))

    def percorrer_arquivo(self, endereco, dica_serie, profundidade):
        if profundidade > PROFUNDIDADE_MAX:
            return
        if endereco in self.visitados:
            return
        self.visitados.add(endereco)
        self.visitados_ordem.append(endereco)
        meus = []
        anteriores = self.adiados
        self.adiados = meus
        try:
            raiz = self.ler_arquivo(endereco)
            if raiz is not None:
                self.percorrer_fluxo(raiz, dica_serie, profundidade, endereco)
        finally:
            self.adiados = anteriores
        for alvo, dica in meus:
            self.percorrer_arquivo(alvo, dica, profundidade + 1)

    def percorrer_fluxo(self, raiz, dica_serie, profundidade, base):
        if isinstance(raiz, list):
            for item in raiz:
                self.percorrer_no(como_json(item), dica_serie, profundidade, base)
        elif isinstance(raiz, dict):
            raso = {}
            for chave, valor in raiz.items():
                if isinstance(valor, list) and lower(chave) in LISTAS_EM_FLUXO:
                    dica = dica_da_chave(chave)
                    if dica is None:
                        dica = dica_serie
                    for item in valor:
                        self.percorrer_no(como_json(item), dica, profundidade, base)
                else:
                    v = como_json(valor)
                    # (LinkedHashMap.put: chave repetida fica no lugar da primeira — o dict tambem)
                    raso[chave] = v if v is not None else NULO
            self.percorrer_no(raso, dica_serie, profundidade, base)
        else:
            self.percorrer_no(como_json(raiz), dica_serie, profundidade, base)

    def ler_config(self, o, base):
        if self.endereco_metadados is None:
            t = texto(o, "metadados", "metadata")
            if t is not None:
                r = resolver(base, t)
                if r is not None:
                    self.endereco_metadados = r

    def percorrer_no(self, no, dica_serie, profundidade, base):
        if isinstance(no, list):
            for item in no:
                self.percorrer_no(item, dica_serie, profundidade, base)
        elif isinstance(no, dict):
            if eh_titulo(no):
                self.guardar(no, dica_serie, base)
                return
            self.ler_config(no, base)
            # Estrelas.definirFonte(no.opt("atores") ?: no.opt("estrelas") ?: no.opt("grandes_estrelas"), base)
            if self.fonte_estrelas is None:
                v = no.get("atores")
                if v is None:
                    v = no.get("estrelas")
                if v is None:
                    v = no.get("grandes_estrelas")
                if isinstance(v, str) and v.strip():
                    self.fonte_estrelas, self.base_estrelas = v.strip(), base
                elif isinstance(v, (dict, list)):
                    self.fonte_estrelas, self.base_estrelas = v, base
            for chave in list(no.keys()):
                cl = lower(chave)
                if cl == "streamings":
                    continue
                if cl in ("metadados", "metadata"):
                    continue
                if cl in ("tema", "temas"):
                    continue
                if _eh_chave(CHAVES_SITES_IGUAIS, chave) or _eh_chave(CHAVES_FONTES_IGNORADAS, chave):
                    continue
                if _eh_chave(CHAVES_PLACAR, chave):
                    continue
                if cl in CHAVES_LEGENDAS:
                    continue
                if cl in ("canais", "channels", "radios", "guia"):
                    continue
                if cl in ("atores", "estrelas", "grandes_estrelas"):
                    continue
                if cl == "novelas":
                    v = no.get(chave)
                    if isinstance(v, str):
                        self.novelas.anotar_endereco(resolver(base, v))
                    elif isinstance(v, list):
                        for item in v:
                            if isinstance(item, str):
                                self.novelas.anotar_endereco(resolver(base, item))
                            elif isinstance(item, dict):
                                self.novelas.anotar_endereco(None)
                                self.novelas.anotar_titulo(
                                    opt_int(item, "tmdb_id", opt_int(item, "tmdbId", opt_int(item, "id", 0))))
                    else:
                        self.novelas.anotar_endereco(None)
                dica = dica_da_chave(chave)
                if dica is None:
                    dica = dica_serie
                self.percorrer_no(no.get(chave), dica, profundidade, base)
        elif isinstance(no, str):
            if parece_json(no):
                alvo = resolver(base, no)
                if alvo is None:
                    return
                if self.novelas.eh_arquivo(base):
                    self.novelas.anotar_endereco(alvo)
                fila = self.adiados
                if fila is not None:
                    fila.append((alvo, dica_serie))
                else:
                    self.percorrer_arquivo(alvo, dica_serie, profundidade + 1)

    def guardar(self, o, dica_serie, base):
        i = opt_int(o, "tmdb_id", opt_int(o, "tmdbId", opt_int(o, "id", 0)))
        nome = texto(o, "title", "name", "titulo", "nome") or "Carregando informações..."
        if i == 0 and nome == "Carregando informações...":
            return
        tipo = texto(o, "type", "media_type", "tipo")
        tipo = lower(tipo) if tipo is not None else None
        if tipo in ("tv", "serie", "série", "show"):
            serie = True
        elif tipo in ("movie", "filme"):
            serie = False
        elif "seasons" in o or "temporadas" in o or "episodes" in o or "episodios" in o:
            serie = True
        else:
            serie = dica_serie if dica_serie is not None else False

        ponteiro = None
        for c in ("file", "arquivo", "json", "url", "link", "path", "src"):
            t = texto(o, c)
            if t is not None and parece_json(t):
                ponteiro = t
                break
        if ponteiro is not None:
            ponteiro = resolver(base, ponteiro)

        chave = ("%s%d" % ("t" if serie else "m", i)) if i > 0 else "n" + lower(nome)
        a = o.get("anime")
        if isinstance(a, bool):
            eh_anime = a
        elif isinstance(a, (int, float)) and not isinstance(a, bool):
            eh_anime = (_java_long_para_int(int(a)) if isinstance(a, int) else int(a)) != 0
        elif isinstance(a, str):
            eh_anime = lower(a.strip()) in ("true", "sim", "1")
        else:
            eh_anime = False
        if i > 0 and opt_boolean(o, "so_marca", False):
            if eh_anime:
                self.marcas_pendentes.add(chave)
            return
        if self.novelas.eh_arquivo(base):
            self.novelas.anotar_titulo(i)
            if ponteiro is not None:
                self.novelas.anotar_endereco(ponteiro)

        colecao = " / ".join(lista_de_textos(o, "colect", "collection", "colecao", "coleção"))
        colecao = colecao if colecao.strip() else None
        kids = lista_de_textos(o, "kids", "infantil", "infantis", "kids_colect", "colect_kids")
        capa_tema = lista_de_textos(o, "capa_tema", "capatema", "capa-tema", "tema_capa")
        if capa_tema and i > 0:
            self.capas.anotar(capa_tema, serie, i, texto(o, "added_at", "adicionado_em", "date", "data"))
        self.poster.anotar(serie, i, texto(o, "poster_em_alta", "poster_alta", "poster_destaque"))

        novo = Titulo(
            tmdb_id=i, nome=nome, serie=serie, fontes=ler_fontes(o),
            youtube=texto(o, "youtube", "trailer"), colecao=colecao, kids=kids,
            adicionado_em=texto(o, "added_at", "adicionado_em", "date", "data"),
            detalhe=ponteiro,
            streamings=lista_de_textos(o, "provider", "providers", "streaming", "streamings",
                                       "plataforma", "plataformas", "provedor"),
            anime=eh_anime)

        antigo = self.achados.get(chave)
        if antigo is None:
            self.achados[chave] = novo
            return
        antigo.fontes = distinct_by(antigo.fontes + novo.fontes, chave_fonte)
        if novo.streamings:
            antigo.streamings = distinct_by(antigo.streamings + novo.streamings, chave_streaming)
        if novo.kids:
            antigo.kids = distinct_by(antigo.kids + novo.kids, lambda x: lower(sem_acento(x)))
        if novo.colecao is not None and novo.colecao.strip():
            partes = (antigo.colecao.split(" / ") if antigo.colecao is not None else []) + novo.colecao.split(" / ")
            partes = [p.strip() for p in partes]
            partes = [p for p in partes if p]
            partes = distinct_by(partes, lambda x: lower(sem_acento(x)))
            j = " / ".join(partes)
            antigo.colecao = j if j.strip() else None
        data_nova = novo.adicionado_em
        if data_nova is not None and _maior_kotlin(data_nova, antigo.adicionado_em or ""):
            antigo.adicionado_em = data_nova
        if (antigo.youtube is None or not antigo.youtube.strip()) and novo.youtube is not None and novo.youtube.strip():
            antigo.youtube = novo.youtube
        if novo.anime:
            antigo.anime = True


def _utf16(s):
    return s.encode("utf-16-be", "surrogatepass")


def _maior_kotlin(a, b):
    """a > b do Kotlin (compara em UTF-16)"""
    return _utf16(a) > _utf16(b)


_RX_DATA_ISO = re.compile(r"^\d{4}-\d{2}-\d{2}$", re.A)
_RX_DATA_BR = re.compile(r"^(\d{2})/(\d{2})/(\d{4})", re.A)


def data_de_adicao(t):
    if t.adicionado_em is None:
        return None
    d = t.adicionado_em.strip()
    iso = _take_utf16(d, 10)
    if _RX_DATA_ISO.match(iso):
        return iso
    m = _RX_DATA_BR.search(d)
    if m:
        return "%s-%s-%s" % (m.group(3), m.group(2), m.group(1))
    return None


def mais_novos_primeiro(lista):
    if len(lista) < 2:
        return lista
    datas = [(t, data_de_adicao(t)) for t in lista]
    com = [(t, d) for t, d in datas if d is not None]
    sem = [t for t, d in datas if d is None]
    import functools
    com_ord = sorted(com, key=lambda x: _utf16(x[1]), reverse=True)
    return [t for t, _ in com_ord] + sem


# ---------------------------------------------------------------------------
# os metadados (Metadados.aplicar)
# ---------------------------------------------------------------------------
IMG = "https://image.tmdb.org/t/p/w500"
IMG_GRANDE = "https://image.tmdb.org/t/p/w1280"


def ficha_do_metadados(d):
    """lerFicha do app: so os campos que ele le (null = pula)"""
    f = {"nome": None, "original": None, "capa": None, "fundo": None, "data": None,
         "nota": None, "generos": [], "redes": [], "nao_existe": False}
    for k, v in d.items():
        if v is None:
            continue
        if k == "n":
            f["nome"] = _como_texto(v)
        elif k == "o":
            f["original"] = _como_texto(v)
        elif k == "capa":
            f["capa"] = _como_texto(v)
        elif k == "fundo":
            f["fundo"] = _como_texto(v)
        elif k == "data":
            f["data"] = _como_texto(v)
        elif k == "nota":
            f["nota"] = float(v) if not isinstance(v, str) else float(v)
        elif k == "gen":
            f["generos"] = [x for x in v if isinstance(x, str)] if isinstance(v, list) else []
        elif k == "redes":
            f["redes"] = [x for x in v if isinstance(x, str)] if isinstance(v, list) else []
        elif k == "x":
            f["nao_existe"] = True
    return f


def _como_texto(v):
    if isinstance(v, str):
        return v
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, (int, float)):
        return str(v) if isinstance(v, int) else _java_double(v)
    return str(v)


def aplicar_ficha(t, f):
    """Metadados.aplicar, para UM titulo"""
    if f["nome"] is not None and f["nome"].strip():
        t.nome = f["nome"]
    t.nome_original = f["original"]
    t.capa = IMG + f["capa"] if f["capa"] is not None else None
    t.fundo = IMG_GRANDE + f["fundo"] if f["fundo"] is not None else None
    t.ano = _to_int_kotlin(_take_utf16(f["data"], 4)) if f["data"] is not None else None
    t.lancamento = f["data"] if f["data"] is not None and len(f["data"]) >= 4 else None
    t.nota = f["nota"] if f["nota"] is not None and f["nota"] > 0 else None
    if f["generos"]:
        t.generos = f["generos"]
    if f["redes"]:
        t.redes = f["redes"]
    t.tem_ficha = True


def aplicar_metadados(lista, filmes, series):
    n = 0
    for t in lista:
        if t.tmdb_id <= 0:
            continue
        f = (series if t.serie else filmes).get(t.tmdb_id)
        if f is None:
            continue
        if f["nao_existe"]:
            continue
        aplicar_ficha(t, f)
        n += 1
    return n
