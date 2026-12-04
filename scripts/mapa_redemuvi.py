#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
ROBO DO REDEMUVI (TeamViannaREPO) — monta o MAPA da conta para o CINE GO.

Grava (so quando o conteudo MUDA — nada de commit a toa):
  MATRIX/redemuvi_filmes.txt   tmdb  stream_id  ext
  MATRIX/redemuvi_series.txt   tmdb  temporada  episodio  episode_id  ext
  MATRIX/redemuvi_canais.txt   stream_id  nome  epg_channel_id  categoria

Cada arquivo comeca com "#gerado<TAB><milissegundos>". NENHUM traz usuario
ou senha: o app monta o endereco com a conta dele.

A CONTA vem dos Secrets do GitHub (nunca do codigo):
  REDEMUVI_USUARIO  e  REDEMUVI_SENHA

Regras da RedeMuvi respeitadas: so LISTAS e FICHAS (get_*), nunca link de
play; um pedido por vez por tipo, com pausa; 401/403/429 = para tudo.

As fichas (get_vod_info / get_series_info) ficam guardadas em
.robo_redemuvi/ (cache do GitHub Actions, fora do repositorio): cada rodada
so pede as NOVAS ou as que mudaram (last_modified).

(04/12) SERIES COM EPISODIO NOVO: o painel NAO muda o last_modified quando
sobe episodio numa serie que ja existe (The Chosen: o 6x04 subiu e ficou 2
semanas fora do mapa). Agora, alem do last_modified:
  • EM ANDAMENTO (episodio novo nos ultimos REDEMUVI_DIAS_ANDAMENTO dias,
    padrao 60): a ficha e pedida de novo a cada rodada (2 h);
  • as OUTRAS: em rodizio, as mais antigas primeiro — todas pelo menos uma
    vez a cada REDEMUVI_DIAS_VOLTA dias (padrao 7);
  • as que nunca foram conferidas assim (o cache de antes): primeiro as de
    episodio subido mais recente (o numero do episodio no painel cresce com
    o tempo), REDEMUVI_PRIMEIRA_VOLTA (padrao 1200) por rodada.
  Ficha que volta VAZIA para serie que tinha episodios: fica o que tinha
  (resposta ruim do painel nao apaga a serie do mapa).

(16/11, noite) PRAZO POR RODADA: a conta NAO manda o tmdb na lista de
filmes — cada filme precisa da ficha (~1,5 s cada). Agora:
  • as fichas sao pedidas em PARALELO (REDEMUVI_FICHAS_JUNTAS, padrao 4 —
    a conta aceita 100 conexoes);
  • a rodada tem PRAZO (REDEMUVI_PRAZO_MIN, padrao 35 min): canais primeiro
    (rapido), depois filmes ate a metade do prazo, depois series ate o fim.
    O que faltou fica para a proxima rodada (a cada 2 h);
  • as fichas sao guardadas a cada 200 (cancelou no meio? nada se perde) e
    o txt e gravado mesmo com o prazo no fim.
"""
import json
import os
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
import urllib.error
import urllib.parse
import urllib.request

SERVIDORES = [
    "https://api.redemuvi.lat",
    "https://api.redemuviapi.lat",
    "http://api.redemuvi.lat",
    "http://api.redemuviapi.lat",
]
AGENTE = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36"
SAIDA = os.environ.get("REDEMUVI_SAIDA", "MATRIX")
ESTADO = os.environ.get("REDEMUVI_ESTADO", ".robo_redemuvi")
MAX_FICHAS_FILMES = int(os.environ.get("REDEMUVI_MAX_FICHAS_FILMES", "20000"))
MAX_FICHAS_SERIES = int(os.environ.get("REDEMUVI_MAX_FICHAS_SERIES", "6000"))
PAUSA = float(os.environ.get("REDEMUVI_PAUSA", "0.25"))
JUNTAS = max(1, int(os.environ.get("REDEMUVI_FICHAS_JUNTAS", "4")))
PRAZO_S = float(os.environ.get("REDEMUVI_PRAZO_MIN", "35")) * 60
GUARDAR_A_CADA = 200
# (04/12) as series que o last_modified nao avisa
DIAS_ANDAMENTO = float(os.environ.get("REDEMUVI_DIAS_ANDAMENTO", "60"))
MAX_ANDAMENTO = int(os.environ.get("REDEMUVI_MAX_ANDAMENTO", "800"))
DIAS_VOLTA = float(os.environ.get("REDEMUVI_DIAS_VOLTA", "7"))
PRIMEIRA_VOLTA = int(os.environ.get("REDEMUVI_PRIMEIRA_VOLTA", "1200"))
RODADAS_POR_DIA = 12            # o robo roda de 2 em 2 h
DE_NOVO_EM_S = 100 * 60         # em andamento: no maximo uma vez a cada ~2 h

INICIO = time.time()


def falta():
    """segundos que ainda faltam no prazo da rodada"""
    return PRAZO_S - (time.time() - INICIO)


def fichas_em_paralelo(itens, pedir, ate, ao_guardar):
    """
    Chama pedir(item) para cada item, JUNTAS de cada vez, ate o momento
    [ate] (segundos desde o INICIO). Devolve (resultados, parou_por_recusa).
    ao_guardar() e chamado a cada GUARDAR_A_CADA respostas.
    """
    resultados, recusou = [], threading.Event()
    trava = threading.Lock()
    feitos = [0]

    def um(item):
        if recusou.is_set() or time.time() - INICIO > ate:
            return None
        try:
            r = pedir(item)
        except Recusou:
            recusou.set()
            return None
        except Exception:
            return None
        time.sleep(PAUSA)
        return (item, r)

    with ThreadPoolExecutor(max_workers=JUNTAS) as grupo:
        pendentes = set()
        fila = iter(itens)
        def encher():
            while len(pendentes) < JUNTAS * 2 and not recusou.is_set() and time.time() - INICIO <= ate:
                try:
                    pendentes.add(grupo.submit(um, next(fila)))
                except StopIteration:
                    return
        encher()
        while pendentes:
            for f in as_completed(list(pendentes)):
                pendentes.discard(f)
                r = f.result()
                if r is not None:
                    with trava:
                        resultados.append(r)
                        feitos[0] += 1
                        if feitos[0] % GUARDAR_A_CADA == 0:
                            ao_guardar(resultados)
                encher()
                break
    return resultados, recusou.is_set()

FAZER_SERIES = os.environ.get("REDEMUVI_SERIES", "1") != "0"

USUARIO = os.environ.get("REDEMUVI_USUARIO", "").strip()
SENHA = os.environ.get("REDEMUVI_SENHA", "").strip()


class Recusou(Exception):
    """401/403/429: a conta recusou — para tudo (nada de insistir)."""


def log(msg):
    # a senha nunca vai para o log (o GitHub tambem mascara os Secrets)
    if SENHA:
        msg = msg.replace(SENHA, "***")
    if USUARIO:
        msg = msg.replace(USUARIO, "***")
    print(msg, flush=True)


class Conta:
    def __init__(self):
        self.base = None

    def _pedir(self, base, params, prazo=90):
        q = {"username": USUARIO, "password": SENHA}
        q.update(params)
        url = base + "/player_api.php?" + urllib.parse.urlencode(q)
        req = urllib.request.Request(url, headers={"User-Agent": AGENTE, "Accept": "application/json"})
        with urllib.request.urlopen(req, timeout=prazo) as r:
            corpo = r.read()
        return json.loads(corpo.decode("utf-8", "replace") or "null")

    def conectar(self):
        for base in SERVIDORES:
            try:
                j = self._pedir(base, {}, prazo=30)
            except urllib.error.HTTPError as e:
                if e.code in (401, 403, 429):
                    raise Recusou(f"o login respondeu HTTP {e.code}")
                log(f"{base}: HTTP {e.code}")
                continue
            except Exception as e:  # sem conexao, certificado...
                log(f"{base}: {type(e).__name__}")
                continue
            info = (j or {}).get("user_info") or {}
            if str(info.get("auth")) != "1":
                raise Recusou("a conta nao autenticou (auth != 1)")
            if str(info.get("status", "")).lower() != "active":
                raise Recusou(f"a conta nao esta ativa (status {info.get('status')})")
            self.base = base
            log(f"conta OK em {base} — vence {info.get('exp_date')}, conexoes {info.get('max_connections')}")
            return
        raise RuntimeError("nenhum servidor respondeu")

    def api(self, acao, prazo=120, **extra):
        params = {"action": acao}
        params.update({k: str(v) for k, v in extra.items()})
        for tentativa in range(2):
            try:
                return self._pedir(self.base, params, prazo=prazo)
            except urllib.error.HTTPError as e:
                if e.code in (401, 403, 429):
                    raise Recusou(f"{acao} respondeu HTTP {e.code}")
                if tentativa == 1:
                    raise
            except (urllib.error.URLError, TimeoutError, ConnectionError):
                if tentativa == 1:
                    raise
            time.sleep(3)


def inteiro(v):
    try:
        n = int(str(v).strip())
        return n if n > 0 else None
    except (TypeError, ValueError):
        return None


def ext_de(v, padrao="mp4"):
    s = str(v or "").strip().lstrip(".").lower()
    return s if 2 <= len(s) <= 5 and s.isalnum() else padrao


def tmdb_de(obj):
    if not isinstance(obj, dict):
        return None
    for k in ("tmdb", "tmdb_id"):
        n = inteiro(obj.get(k))
        if n:
            return n
    return None


def ler_estado(nome):
    try:
        with open(os.path.join(ESTADO, nome), encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return {}


def gravar_estado(nome, dados):
    os.makedirs(ESTADO, exist_ok=True)
    tmp = os.path.join(ESTADO, nome + ".tmp")
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(dados, f, separators=(",", ":"))
    os.replace(tmp, os.path.join(ESTADO, nome))


def lista_por_categoria(conta, acao_lista, acao_cats):
    """a lista inteira; se o painel nao der de uma vez, categoria por categoria"""
    try:
        tudo = conta.api(acao_lista, prazo=180)
        if isinstance(tudo, list):
            return tudo
    except Recusou:
        raise
    except Exception as e:
        log(f"{acao_lista} de uma vez falhou ({type(e).__name__}) — indo por categoria")
    cats = conta.api(acao_cats) or []
    vistos, saida = set(), []
    for c in cats:
        cid = (c or {}).get("category_id")
        if cid is None:
            continue
        try:
            parte = conta.api(acao_lista, category_id=cid) or []
        except Recusou:
            raise
        except Exception as e:
            log(f"categoria {cid}: {type(e).__name__}")
            continue
        for item in parte if isinstance(parte, list) else []:
            chave = json.dumps([item.get("stream_id"), item.get("series_id")])
            if chave not in vistos:
                vistos.add(chave)
                saida.append(item)
        time.sleep(PAUSA)
    return saida


def filmes(conta):
    lista = lista_por_categoria(conta, "get_vod_streams", "get_vod_categories")
    log(f"filmes na conta: {len(lista)}")
    fichas = ler_estado("filmes_tmdb.json")      # stream_id -> tmdb (0 = a ficha nao diz)
    linhas, sem_tmdb = {}, []
    for it in lista:
        sid = inteiro(it.get("stream_id"))
        if not sid:
            continue
        ext = ext_de(it.get("container_extension"))
        tmdb = tmdb_de(it) or inteiro(fichas.get(str(sid)))
        if tmdb:
            linhas.setdefault(tmdb, (sid, ext))
        elif str(sid) not in fichas:
            sem_tmdb.append((sid, ext))
    # (16/11) ate a METADE do prazo (o resto e das series), em paralelo
    ate = (PRAZO_S / 2) if FAZER_SERIES else PRAZO_S

    def pedir(item):
        sid, _ = item
        j = conta.api("get_vod_info", prazo=30, vod_id=sid) or {}
        return tmdb_de((j or {}).get("info")) or tmdb_de((j or {}).get("movie_data"))

    def anotar(resultados):
        for (sid, _), tmdb in resultados:
            fichas[str(sid)] = tmdb or 0
        gravar_estado("filmes_tmdb.json", fichas)

    resultados, recusou = fichas_em_paralelo(sem_tmdb[:MAX_FICHAS_FILMES], pedir, ate, anotar)
    anotar(resultados)
    for (sid, ext), tmdb in resultados:
        if tmdb:
            linhas.setdefault(tmdb, (sid, ext))
    if sem_tmdb:
        log(f"fichas de filmes: {len(resultados)} pedidas agora, {max(0, len(sem_tmdb) - len(resultados))} ficam para as proximas rodadas")
    saida = [f"{tmdb}\t{sid}\t{ext}" for tmdb, (sid, ext) in sorted(linhas.items())]
    if recusou:
        gravar("redemuvi_filmes.txt", saida)
        raise Recusou("get_vod_info recusou")
    return saida


def series(conta):
    lista = lista_por_categoria(conta, "get_series", "get_series_categories")
    log(f"series na conta: {len(lista)}")
    # series_id -> {"lm": last_modified, "tmdb": n, "eps": [[t, e, id, ext]],
    #               "visto": quando a ficha foi pedida, "rec": o episodio mais novo (quando subiu)}
    estado = ler_estado("series.json")
    agora = int(time.time())
    pendentes, resto = [], []
    for it in lista:
        sid = inteiro(it.get("series_id"))
        if not sid:
            continue
        lm = str(it.get("last_modified") or "")
        guardado = estado.get(str(sid))
        if guardado is None or guardado.get("lm") != lm:
            pendentes.append((sid, lm, tmdb_de(it)))
        else:
            if not guardado.get("tmdb") and tmdb_de(it):
                guardado["tmdb"] = tmdb_de(it)
            resto.append(((sid, lm, tmdb_de(it)), guardado))
    # as novas primeiro (as que mudaram depois)
    pendentes.sort(key=lambda p: str(p[0]) in estado)
    n_mudaram = len(pendentes)

    # (04/12) o que o last_modified nao avisa: EM ANDAMENTO a cada rodada...
    def maior_eid(g):
        return max((inteiro(e[2]) or 0 for e in (g.get("eps") or []) if len(e) > 2), default=0)
    andamento = [(item, g) for item, g in resto
                 if g.get("visto") and agora - (g.get("rec") or 0) < DIAS_ANDAMENTO * 86400
                 and agora - g["visto"] >= DE_NOVO_EM_S]
    andamento.sort(key=lambda x: -(x[1].get("rec") or 0))
    andamento = andamento[:MAX_ANDAMENTO]
    ja = {item[0] for item, _ in andamento}
    # ... as que nunca foram conferidas (cache de antes): episodio mais novo primeiro ...
    nunca = [(item, g) for item, g in resto if not g.get("visto") and item[0] not in ja]
    nunca.sort(key=lambda x: -maior_eid(x[1]))
    nunca = nunca[:PRIMEIRA_VOLTA]
    ja.update(item[0] for item, _ in nunca)
    # ... e o RODIZIO: as conferidas ha mais tempo, todas a cada DIAS_VOLTA dias
    por_rodada = max(100, -(-len(lista) // int(max(1, DIAS_VOLTA * RODADAS_POR_DIA))))
    rodizio = [(item, g) for item, g in resto
               if g.get("visto") and item[0] not in ja and agora - g["visto"] >= 86400]
    rodizio.sort(key=lambda x: x[1]["visto"])
    rodizio = rodizio[:por_rodada]
    pendentes += [item for item, _ in andamento] + [item for item, _ in nunca] + [item for item, _ in rodizio]
    log(f"fichas de series a pedir: {n_mudaram} novas/mudaram + {len(andamento)} em andamento + "
        f"{len(nunca)} nunca conferidas + {len(rodizio)} do rodizio")

    def pedir(item):
        sid, lm, tmdb_lista = item
        return conta.api("get_series_info", prazo=45, series_id=sid) or {}

    def anotar(resultados):
        for item, j in resultados:
            guardar_serie(item, j)
        resultados_ja.extend(resultados)
        resultados.clear()
        gravar_estado("series.json", estado)

    def guardar_serie(item, j):
        sid, lm, tmdb_lista = item
        tmdb = tmdb_lista or tmdb_de(j.get("info"))
        antes = estado.get(str(sid)) or {}
        mais_novo = 0
        eps = []
        temporadas = j.get("episodes") or {}
        if isinstance(temporadas, list):   # alguns paineis mandam lista de listas
            temporadas = {str(i + 1): v for i, v in enumerate(temporadas)}
        for chave_t, lista_eps in (temporadas.items() if isinstance(temporadas, dict) else []):
            for ep in lista_eps or []:
                eid = inteiro(ep.get("id"))
                t = inteiro(ep.get("season")) or inteiro(chave_t)
                n = inteiro(ep.get("episode_num"))
                if eid and t and n:
                    eps.append([t, n, eid, ext_de(ep.get("container_extension"))])
                    mais_novo = max(mais_novo, inteiro(ep.get("added")) or 0)
        velhos = antes.get("eps") or []
        if not eps and velhos:
            # resposta vazia para serie que tinha episodios: fica o que tinha
            # (sem marcar como vista: tenta de novo na proxima rodada)
            return
        # quando subiu o episodio mais novo: o "added" do painel; sem ele, a
        # hora em que o robo viu episodio NOVO (serie nova conta como nova)
        chaves_velhas = {(e[0], e[1]) for e in velhos if len(e) > 1}
        apareceu = any((e[0], e[1]) not in chaves_velhas for e in eps)
        rec = antes.get("rec") or 0
        if mais_novo > 10 ** 11:          # veio em milissegundos
            mais_novo //= 1000
        if mais_novo:
            rec = max(rec, min(mais_novo, agora))
        if apareceu and (velhos or not mais_novo):
            rec = max(rec, agora)
        estado[str(sid)] = {"lm": lm, "tmdb": tmdb or 0, "eps": eps, "visto": agora, "rec": rec}

    resultados_ja = []
    resultados, recusou = fichas_em_paralelo(pendentes[:MAX_FICHAS_SERIES], pedir, PRAZO_S, anotar)
    anotar(resultados)
    pedidas = len(resultados_ja)
    # serie que saiu da conta sai do mapa
    na_conta = {str(inteiro(it.get("series_id"))) for it in lista}
    for sid in list(estado.keys()):
        if sid not in na_conta:
            del estado[sid]
    gravar_estado("series.json", estado)
    if pendentes:
        log(f"fichas de series: {pedidas} pedidas agora, {max(0, len(pendentes) - pedidas)} ficam para as proximas rodadas")
    linhas, vistos = [], set()
    for sid in sorted(estado, key=lambda s: int(s)):
        s = estado[sid]
        tmdb = inteiro(s.get("tmdb"))
        if not tmdb:
            continue
        for t, n, eid, ext in sorted(s.get("eps") or []):
            if (tmdb, t, n) in vistos:
                continue
            vistos.add((tmdb, t, n))
            linhas.append(f"{tmdb}\t{t}\t{n}\t{eid}\t{ext}")
    if recusou:
        gravar("redemuvi_series.txt", linhas)
        raise Recusou("get_series_info recusou")
    return linhas


def canais(conta):
    cats = {}
    try:
        for c in conta.api("get_live_categories") or []:
            cats[str((c or {}).get("category_id"))] = str((c or {}).get("category_name") or "").replace("\t", " ").strip()
    except Recusou:
        raise
    except Exception as e:
        log(f"categorias de canais: {type(e).__name__}")
    lista = lista_por_categoria(conta, "get_live_streams", "get_live_categories")
    log(f"canais na conta: {len(lista)}")
    linhas = []
    for it in lista:
        sid = inteiro(it.get("stream_id"))
        nome = str(it.get("name") or "").replace("\t", " ").replace("\n", " ").strip()
        if not sid or not nome:
            continue
        epg = str(it.get("epg_channel_id") or "").replace("\t", " ").strip()
        cat = cats.get(str(it.get("category_id")), "")
        linhas.append(f"{sid}\t{nome}\t{epg}\t{cat}")
    return linhas


def gravar(nome, linhas):
    """grava so se o conteudo mudou (fora a linha #gerado). True = gravou"""
    if not linhas:
        log(f"{nome}: lista vazia — o arquivo antigo fica")
        return False
    caminho = os.path.join(SAIDA, nome)
    novo = "\n".join(linhas) + "\n"
    try:
        with open(caminho, encoding="utf-8") as f:
            antigo = f.read()
        if antigo.split("\n", 1)[-1] == novo:
            log(f"{nome}: igual ({len(linhas)} linhas)")
            return False
    except FileNotFoundError:
        pass
    os.makedirs(SAIDA, exist_ok=True)
    tmp = caminho + ".tmp"
    with open(tmp, "w", encoding="utf-8", newline="\n") as f:
        f.write(f"#gerado\t{int(time.time() * 1000)}\n" + novo)
    os.replace(tmp, caminho)
    log(f"{nome}: gravado ({len(linhas)} linhas)")
    return True


def main():
    if not USUARIO or not SENHA:
        log("ERRO: faltam os Secrets REDEMUVI_USUARIO e REDEMUVI_SENHA")
        return 1
    conta = Conta()
    try:
        conta.conectar()
        # (16/11) canais primeiro (rapido); filmes ate a metade do prazo; series ate o fim
        for nome, func in (("redemuvi_canais.txt", canais),
                           ("redemuvi_filmes.txt", filmes),
                           ("redemuvi_series.txt", series)):
            try:
                gravar(nome, func(conta))
            except Recusou:
                raise
            except Exception as e:
                log(f"{nome}: {type(e).__name__}: {e}")
    except Recusou as e:
        log(f"PAROU: a conta recusou ({e}). Nada foi insistido.")
        return 0
    except Exception as e:
        log(f"ERRO: {type(e).__name__}: {e}")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
