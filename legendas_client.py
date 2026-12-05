"""
Cliente Python para a API pública do Legendas.net (v1) — busca pelo NOME da série.

Endpoints usados (documentação: https://desenvolvedor.legendas.net/reference/searchtv):
  POST /api/v1/login               -> access_token JWT (expira em 1h, limite 6/min por IP)
  GET  /api/v1/search/tv           -> busca legendas de séries (limite 30/min, cache de 45s)
  GET  /api/v1/download/tv/{file}  -> baixa o arquivo da legenda

Dependência:  pip install requests

Uso: edite EMAIL e PASSWORD no bloco CONFIGURAÇÃO abaixo e execute:
  python legendas_client.py

Por que a busca por nome é feita em duas etapas
-----------------------------------------------
A busca da API é textual (cobre name + release_name + tmdb_series_name) e devolve
LEGENDAS, não séries, 25 por página. Buscar "FBI" traz também "FBI: International",
"FBI: Most Wanted" etc., e a série exata pode ficar em páginas seguintes. Por isso:
  1) lê TODAS as páginas da busca pelo nome e agrupa as legendas por série (TMDB ID);
  2) escolhe a série (automático quando o nome bate exatamente com uma só; senão você
     escolhe numa lista) e só então busca as legendas daquele TMDB ID/temporada/episódio.
"""

from __future__ import annotations
try:
    import env_loader  # carrega o .env (credenciais fora do Git)
except ImportError:
    pass
import os

import json
import sys
import time
from collections import Counter
from pathlib import Path
from typing import Any
from urllib.parse import unquote, urlsplit

import requests

# =============================== CONFIGURAÇÃO ===============================
EMAIL = os.environ.get("LEGENDAS_EMAIL") or "falecompj@gmail.com"
PASSWORD = os.environ.get("LEGENDAS_SENHA", "")
DEST_DIR = "legendas"     # pasta de destino dos arquivos baixados

# OPCIONAL: chave da API do TMDB (gratuita em themoviedb.org). Complementa a lista de séries
# quando o Legendas.net não tem nenhuma legenda da série procurada (ex.: só existem as de
# "FBI: International"): sem a chave a série exata nem aparece na lista. Aceita a "API Key"
# (v3) ou o "Read Access Token" (v4, começa com "eyJ").
TMDB_API_KEY = os.environ.get("TMDB_API_KEY", "")
# ===========================================================================

SITE_URL = "https://legendas.net"
BASE_URL = f"{SITE_URL}/api/v1"
TOKEN_TTL_SECONDS = 3600          # o token expira em 1h
TOKEN_SAFETY_MARGIN = 60          # renova 1 min antes de expirar
MAX_PER_PAGE = 25                 # teto da API (valores maiores são cortados)
MAX_PAGES = 10                    # limite de páginas lidas por consulta (10 x 25 = 250 legendas)


class LegendasError(Exception):
    """Erro genérico ao falar com a API do Legendas.net."""


class LegendasClient:
    def __init__(self, email: str, password: str, timeout: int = 30, max_retries: int = 3):
        self.email = email
        self.password = password
        self.timeout = timeout
        self.max_retries = max_retries
        self.session = requests.Session()
        self._token: str | None = None
        self._token_expires_at: float = 0.0

    # ------------------------------------------------------------------ auth
    def login(self) -> str:
        """Obtém um novo JWT via email + password."""
        resp = self.session.post(
            f"{BASE_URL}/login",
            json={"email": self.email, "password": self.password},
            timeout=self.timeout,
        )
        if resp.status_code == 401:
            raise LegendasError("Credenciais inválidas ou conta não ativada (401).")
        if resp.status_code == 429:
            raise LegendasError("Rate limit do login excedido (6/min por IP). Aguarde um minuto.")
        if resp.status_code == 400:
            raise LegendasError(f"Requisição de login inválida (400): {resp.text}")
        resp.raise_for_status()

        data = resp.json()
        token = data.get("access_token")
        if not token:
            raise LegendasError(f"Resposta de login sem 'access_token': {data}")

        self._token = token
        self._token_expires_at = time.time() + TOKEN_TTL_SECONDS - TOKEN_SAFETY_MARGIN
        return token

    def _get_token(self) -> str:
        if not self._token or time.time() >= self._token_expires_at:
            self.login()
        assert self._token is not None
        return self._token

    # --------------------------------------------------------------- request
    def _request(self, method: str, path: str, **kwargs: Any) -> requests.Response:
        """Requisição autenticada com re-login em 401 e espera em 429."""
        relogged = False
        base_headers = kwargs.pop("headers", {}) or {}
        for attempt in range(1, self.max_retries + 1):
            headers = {**base_headers, "Authorization": f"Bearer {self._get_token()}"}
            url = path if path.startswith("http") else f"{BASE_URL}{path}"
            resp = self.session.request(
                method, url, headers=headers,
                timeout=self.timeout, **kwargs,
            )

            if resp.status_code == 401 and not relogged:
                # JWT expirado/inválido: tenta autenticar de novo uma vez
                self._token = None
                relogged = True
                continue

            if resp.status_code == 429:
                wait = int(resp.headers.get("Retry-After", 0) or 0) or 2 ** attempt * 5
                if attempt == self.max_retries:
                    raise LegendasError("Rate limit excedido (429) após várias tentativas.")
                print(f"[aviso] 429 recebido; aguardando {wait}s...", file=sys.stderr)
                time.sleep(wait)
                continue

            return resp

        raise LegendasError("Número máximo de tentativas excedido.")

    # ---------------------------------------------------------------- search
    def search_tv(
        self,
        *,
        tmdb_id: int | None = None,
        imdb_id: str | None = None,
        season: int | None = None,
        episode: int | None = None,
        name: str | None = None,
        release_name: str | None = None,
        page: int = 1,
        per_page: int = MAX_PER_PAGE,
    ) -> dict[str, Any]:
        """
        Uma página da busca de legendas de séries (endpoint GET /search/tv).

        Pelo menos um entre tmdb_id, imdb_id, season, episode, name e
        release_name é obrigatório (senão a API retorna 400).
        """
        params = {
            "tmdb_id": tmdb_id,
            "imdb_id": imdb_id,
            "tv_season": season,
            "tv_episode": episode,
            "name": name,
            "release_name": release_name,
        }
        params = {k: v for k, v in params.items() if v is not None}

        if not params:
            raise ValueError(
                "Informe ao menos um de: tmdb_id, imdb_id, season, episode, name, release_name."
            )
        if page < 1:
            raise ValueError("page deve ser >= 1.")
        if not 1 <= per_page <= MAX_PER_PAGE:
            raise ValueError(f"per_page deve estar entre 1 e {MAX_PER_PAGE}.")

        params["page"] = page
        params["per_page"] = per_page

        resp = self._request("GET", "/search/tv", params=params)

        if resp.status_code == 400:
            raise LegendasError(f"Parâmetros inválidos (400): {resp.text}")
        if resp.status_code == 401:
            raise LegendasError("JWT ausente/inválido/expirado (401).")
        if resp.status_code == 404:
            raise LegendasError(f"Erro inesperado de busca (404): {resp.text}")
        resp.raise_for_status()
        return resp.json()

    # -------------------------------------------------------------- download
    def download_tv(self, item: dict[str, Any], dest_dir: str | Path = ".") -> Path:
        """
        Baixa a legenda de um item retornado pela busca.

        Usa o campo 'path' do item (ex.: /api/v1/download/tv/1396_1_1/331/arquivo.srt.zip
        ?movie_id=1396&legenda_id=331). O arquivo pode ser .srt, .zip ou .rar.
        """
        item_path = item.get("path")
        if not item_path:
            raise LegendasError(f"Item sem o campo 'path': {list(item)}")

        resp = self._request(
            "GET",
            f"{SITE_URL}{item_path}",
            headers={"Accept": "text/plain"},
        )

        if resp.status_code == 404:
            raise LegendasError("Legenda não encontrada / usuário inválido / falha no R2 (404).")
        if resp.status_code == 401:
            raise LegendasError("JWT ausente/inválido/expirado (401).")
        resp.raise_for_status()

        # Segundo a doc, o 200 pode ser o arquivo OU um aviso de quota (JSON).
        if "application/json" in resp.headers.get("Content-Type", ""):
            raise LegendasError(f"A API retornou JSON em vez do arquivo (quota?): {resp.text}")

        # Nome do arquivo = último trecho do path, sem a query string.
        filename = unquote(urlsplit(item_path).path.rsplit("/", 1)[-1]) or f"legenda_{item.get('id')}"
        dest = Path(dest_dir)
        dest.mkdir(parents=True, exist_ok=True)
        out_path = dest / filename
        out_path.write_bytes(resp.content)
        return out_path


# ---------------------------------------------------------------- utilidades
def extract_items(data: Any) -> list[dict[str, Any]]:
    """Localiza a lista de legendas na resposta paginada (a API usa a chave 'tv_shows')."""
    if isinstance(data, list):
        return data
    if isinstance(data, dict):
        for key in ("tv_shows", "results", "data", "items", "subtitles", "legendas", "result"):
            value = data.get(key)
            if isinstance(value, list):
                return value
        for value in data.values():       # fallback: primeira chave cujo valor seja uma lista
            if isinstance(value, list):
                return value
    return []


def filter_items(items: list[dict[str, Any]], season: int | None,
                 episode: int | None) -> list[dict[str, Any]]:
    """Mantém só os itens cujo season/episode coincidem com o informado."""
    if season is not None:
        items = [i for i in items if i.get("season") == season]
    if episode is not None:
        items = [i for i in items if i.get("episode") == episode]
    return items


def episode_page_url(tmdb_id: Any, season: Any, episode: Any) -> str | None:
    """
    Monta a URL pública da página do episódio, sem depender de haver legendas.

    Padrão observado no campo 'url' devolvido pela API:
      https://legendas.net/tv_episode?tv_id=<tmdb_id>&season=<t>&episode=<e>
    Devolve None se faltar algum dos três dados. Não verifica se a página existe.
    """
    if None in (tmdb_id, season, episode):
        return None
    return f"{SITE_URL}/tv_episode?tv_id={tmdb_id}&season={season}&episode={episode}"


def build_links(item: dict[str, Any]) -> dict[str, Any]:
    """
    Converte um item da busca em um dicionário com as URLs para uso em outra aplicação.

    page_url     -> página pública do episódio no site
    detail_url   -> página pública da legenda (padrão visto no site: tv_legenda?movie_id=&legenda_id=)
    download_url -> URL absoluta do arquivo na API; EXIGE o header
                    'Authorization: Bearer <JWT>' (o token expira em 1h)
    """
    tv_id = item.get("tmdb_id")
    legenda_id = item.get("id")
    path = item.get("path")
    season, episode = item.get("season"), item.get("episode")
    return {
        "id": legenda_id,
        "name": item.get("name"),
        "season": season,
        "episode": episode,
        "release_name": item.get("release_name"),
        "uploader": item.get("uploader"),
        "page_url": item.get("url") or episode_page_url(tv_id, season, episode),
        "detail_url": (f"{SITE_URL}/tv_legenda?movie_id={tv_id}&legenda_id={legenda_id}"
                       if tv_id is not None and legenda_id is not None else None),
        "download_url": f"{SITE_URL}{path}" if path else None,
        "download_requires_auth": True,
    }


# ----------------------------------------------- busca de séries pelo nome
def _norm(text: str | None) -> str:
    return " ".join((text or "").casefold().split())


def fetch_all(client: LegendasClient, max_pages: int = MAX_PAGES,
              **filters: Any) -> tuple[list[dict[str, Any]], bool]:
    """
    Lê todas as páginas de uma busca (até max_pages).
    Devolve (itens, truncado) — truncado=True se ainda havia mais páginas.
    """
    items: list[dict[str, Any]] = []
    for page in range(1, max_pages + 1):
        data = client.search_tv(page=page, per_page=MAX_PER_PAGE, **filters)
        items.extend(extract_items(data))
        if not (isinstance(data, dict) and data.get("has_more")):
            return items, False
    return items, True


def _series_entry(tmdb_id: Any, names: list[str], query: str, count: int,
                  source: str) -> dict[str, Any]:
    wanted = _norm(query)
    normed = {_norm(n) for n in names}
    return {
        "tmdb_id": tmdb_id,
        "name": names[0] if names else "",
        "count": count,                                   # nº de legendas no Legendas.net
        "source": source,                                 # "Legendas.net" ou "TMDB"
        "exact": wanted in normed,                        # o nome bate exatamente
        "starts": any(n.startswith(wanted) for n in normed),
    }


def _sort_series(series: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return sorted(series, key=lambda s: (not s["exact"], not s["starts"], -s["count"],
                                         _norm(s["name"])))


def group_series(items: list[dict[str, Any]], query: str) -> list[dict[str, Any]]:
    """Agrupa as legendas por série (TMDB ID). A exata vem primeiro."""
    names: dict[Any, Counter] = {}
    for it in items:
        tid = it.get("tmdb_id")
        if tid is None:
            continue
        names.setdefault(tid, Counter())[it.get("name") or ""] += 1
    series = [
        _series_entry(tid, [n for n, _ in cnt.most_common()], query, sum(cnt.values()),
                      "Legendas.net")
        for tid, cnt in names.items()
    ]
    return _sort_series(series)


def _tmdb_candidates(name: str) -> dict[Any, list[str]]:
    """Séries do TMDB para o nome (opcional: exige TMDB_API_KEY). Qualquer falha vira {}."""
    if not TMDB_API_KEY or not name:
        return {}
    params: dict[str, Any] = {"query": name, "language": "pt-BR"}
    headers: dict[str, str] = {}
    if TMDB_API_KEY.startswith("eyJ"):            # Read Access Token (v4)
        headers["Authorization"] = f"Bearer {TMDB_API_KEY}"
    else:                                         # API Key (v3)
        params["api_key"] = TMDB_API_KEY
    try:
        resp = requests.get("https://api.themoviedb.org/3/search/tv", params=params,
                            headers=headers, timeout=20)
        results = resp.json().get("results", []) if resp.ok else []
    except (requests.RequestException, ValueError):
        return {}
    return {r["id"]: [n for n in (r.get("name"), r.get("original_name")) if n]
            for r in results if r.get("id") is not None}


def _tmdb_auth() -> tuple[dict[str, Any], dict[str, str]]:
    """(params, headers) de autenticação do TMDB, conforme o tipo de chave."""
    if TMDB_API_KEY.startswith("eyJ"):            # Read Access Token (v4)
        return {}, {"Authorization": f"Bearer {TMDB_API_KEY}"}
    return {"api_key": TMDB_API_KEY}, {}          # API Key (v3)


def fetch_poster_bytes(tmdb_id: Any, size: str = "original") -> bytes:
    """Imagem (bytes) do pôster da série no TMDB. size: 'w185', 'w342', 'w500', 'original'."""
    if not TMDB_API_KEY:
        raise LegendasError("TMDB_API_KEY não configurada (coloque no .env) — "
                            "ela é necessária para o pôster.")
    params, headers = _tmdb_auth()
    params["language"] = "pt-BR"
    try:
        resp = requests.get(f"https://api.themoviedb.org/3/tv/{tmdb_id}", params=params,
                            headers=headers, timeout=20)
        if resp.status_code == 401:
            raise LegendasError("TMDB recusou a chave (TMDB_API_KEY inválida).")
        if not resp.ok:
            raise LegendasError(f"TMDB respondeu HTTP {resp.status_code} para a série {tmdb_id}.")
        poster = resp.json().get("poster_path")
        if not poster:
            raise LegendasError("Essa série não tem pôster no TMDB.")
        img = requests.get(f"https://image.tmdb.org/t/p/{size}{poster}", timeout=60)
        if not img.ok or not img.content:
            raise LegendasError(f"Falha ao baixar a imagem do pôster (HTTP {img.status_code}).")
    except (requests.RequestException, ValueError) as exc:
        raise LegendasError(f"Erro de rede ao buscar o pôster: {exc}") from exc
    return img.content


def download_poster(tmdb_id: Any, dest_dir: str | Path, filename: str = "poster.jpg",
                    size: str = "original") -> Path:
    """Baixa o pôster da série (TMDB) e salva em dest_dir/filename (padrão do Jellyfin)."""
    data = fetch_poster_bytes(tmdb_id, size)
    folder = Path(dest_dir)
    folder.mkdir(parents=True, exist_ok=True)
    target = folder / filename
    target.write_bytes(data)
    return target

def search_series(client: LegendasClient, name: str) -> dict[str, Any]:
    """
    Busca pelo NOME e devolve as séries encontradas:

        {"series": [{"tmdb_id", "name", "count", "source", "exact", "starts"}, ...],
         "truncated": bool,        # True se a leitura parou em MAX_PAGES
         "total_items": int}       # legendas lidas no Legendas.net

    Lê todas as páginas (a série exata pode não estar na primeira). Se nenhuma série tem o
    nome exato e TMDB_API_KEY estiver configurada, completa a lista com séries do TMDB
    (count=0: o Legendas.net não tem legendas dela).
    """
    items, truncated = fetch_all(client, name=name)
    series = group_series(items, name)
    if TMDB_API_KEY and not any(s["exact"] for s in series):
        known = {s["tmdb_id"] for s in series}
        for tid, names in _tmdb_candidates(name).items():
            if tid not in known:
                series.append(_series_entry(tid, names, name, 0, "TMDB"))
        series = _sort_series(series)
    return {"series": series, "truncated": truncated, "total_items": len(items)}


def auto_pick(series: list[dict[str, Any]]) -> Any:
    """TMDB ID escolhido sem dúvida (um único nome exato, ou uma única série); senão None."""
    exact = [s for s in series if s["exact"]]
    if len(exact) == 1:
        return exact[0]["tmdb_id"]
    if not exact and len(series) == 1:
        return series[0]["tmdb_id"]
    return None


def episode_for_series(client: LegendasClient, tmdb_id: Any, season: int | None,
                       episode: int | None) -> dict[str, Any]:
    """
    Legendas de uma série já escolhida (busca por TMDB ID, que é precisa).

    Tenta episódio exato; se não houver, mostra as da temporada (os pacotes "S01" costumam
    vir marcados com episódio 1); se ainda assim nada, devolve lista vazia.
    Devolve {"episode_url", "items", "note", "truncated"}.
    """
    filters: dict[str, Any] = {"tmdb_id": tmdb_id}
    if season is not None:
        filters["season"] = season
    if episode is not None:
        filters["episode"] = episode

    items, truncated = fetch_all(client, **filters)
    items = filter_items(items, season, episode)
    note = ""
    if not items and season is not None and episode is not None:
        season_items, truncated = fetch_all(client, tmdb_id=tmdb_id, season=season)
        season_items = filter_items(season_items, season, None)
        if season_items:
            items = season_items
            note = (f"Nenhuma legenda marcada para S{season}E{episode}; "
                    f"mostrando as {len(items)} da temporada {season}.")
    return {"episode_url": episode_page_url(tmdb_id, season, episode), "items": items,
            "note": note, "truncated": truncated}


def find_episode(client: LegendasClient, name: str, season: int | None = None,
                 episode: int | None = None, tmdb_id: Any = None) -> dict[str, Any]:
    """
    Função para usar em outra aplicação. Busca pelo nome e devolve:

        {"episode_url": "https://legendas.net/tv_episode?...",  # mesmo SEM legendas
         "tmdb_id": 1396, "series": [...], "subtitles": [build_links(...)], "note": ""}

    Se o nome for ambíguo (várias séries e nenhuma exata), 'tmdb_id' e 'episode_url' vêm
    None e 'series' traz as candidatas: escolha uma e chame de novo com tmdb_id=...
    """
    result: dict[str, Any] = {"episode_url": None, "tmdb_id": tmdb_id, "series": [],
                              "subtitles": [], "note": ""}
    if tmdb_id is None:
        info = search_series(client, name)
        result["series"] = info["series"]
        tmdb_id = auto_pick(info["series"])
        result["tmdb_id"] = tmdb_id
        if tmdb_id is None:
            return result
    result["episode_url"] = episode_page_url(tmdb_id, season, episode)
    try:
        ep = episode_for_series(client, tmdb_id, season, episode)
        result["subtitles"] = [build_links(i) for i in ep["items"]]
        result["note"] = ep["note"]
    except (LegendasError, requests.RequestException) as exc:
        result["note"] = f"Erro ao buscar as legendas: {exc}"
    return result


# ------------------------------------------------------- entrada interativa
def ask_text(label: str, required: bool = False) -> str | None:
    """Pergunta um texto; Enter em branco = pular (ou repetir, se obrigatório)."""
    while True:
        value = input(f"{label} ({'obrigatório' if required else 'Enter para pular'}): ").strip()
        if value or not required:
            return value or None
        print("  Campo obrigatório.")


def ask_int(label: str, *, minimum: int, maximum: int | None = None,
            default: int | None = None) -> int | None:
    """Pergunta um inteiro com validação. Enter em branco = default (ou None)."""
    hint = f"Enter para {'usar ' + str(default) if default is not None else 'pular'}"
    while True:
        raw = input(f"{label} ({hint}): ").strip()
        if not raw:
            return default
        try:
            number = int(raw)
        except ValueError:
            print("  Valor inválido: digite um número inteiro.")
            continue
        if number < minimum or (maximum is not None and number > maximum):
            faixa = f">= {minimum}" if maximum is None else f"{minimum} a {maximum}"
            print(f"  Valor fora do intervalo permitido ({faixa}).")
            continue
        return number


def choose_series(series: list[dict[str, Any]]) -> dict[str, Any]:
    """Lista as séries; escolhe sozinho quando não há dúvida, senão pergunta o número."""
    print("\nSéries encontradas:")
    for n, s in enumerate(series, start=1):
        marca = "  <- nome exato" if s["exact"] else ""
        print(f"  [{n}] {s['name']} (TMDB {s['tmdb_id']}) - {s['count']} legenda(s) "
              f"[{s['source']}]{marca}")
    pick = auto_pick(series)
    if pick is not None:
        chosen = next(s for s in series if s["tmdb_id"] == pick)
        print(f"\nSérie escolhida automaticamente: {chosen['name']} (TMDB {chosen['tmdb_id']})")
        return chosen
    print("\nMais de uma série possível e nenhuma com o nome exato.")
    while True:
        number = ask_int("Número da série", minimum=1, maximum=len(series))
        if number:
            return series[number - 1]
        print("  Escolha uma série.")


def choose_item(items: list[dict[str, Any]],
                links: list[dict[str, Any]]) -> dict[str, Any] | None:
    """Lista as legendas com suas URLs e pergunta qual baixar (Enter = nenhuma)."""
    print("\nLegendas:")
    for n, (it, lk) in enumerate(zip(items, links), start=1):
        print(f"  [{n}] {it.get('name')} | S{it.get('season')}E{it.get('episode')} | "
              f"{it.get('release_name')} | por {it.get('uploader')}")
        print(f"      página do episódio : {lk['page_url']}")
        print(f"      página da legenda  : {lk['detail_url']}")
    choice = ask_int("\nNúmero da legenda para baixar", minimum=1, maximum=len(items))
    return items[choice - 1] if choice else None


def main() -> int:
    if EMAIL == "seu@email.com" or PASSWORD == "sua_senha":
        print("Edite EMAIL e PASSWORD no bloco CONFIGURAÇÃO do arquivo.", file=sys.stderr)
        return 1

    client = LegendasClient(EMAIL, PASSWORD)

    try:
        print("\n=== Busca de legendas de séries pelo nome ===\n")
        name = ask_text("Nome da série", required=True)
        season = ask_int("Temporada", minimum=0)
        episode = ask_int("Episódio", minimum=0)
    except (KeyboardInterrupt, EOFError):
        print("\nCancelado.")
        return 130

    # ---- 1) séries com esse nome
    print("\nBuscando séries (lendo todas as páginas)...")
    try:
        info = search_series(client, name)
    except (LegendasError, ValueError, requests.RequestException) as exc:
        print(f"Erro na busca: {exc}", file=sys.stderr)
        return 1

    series = info["series"]
    if info["truncated"]:
        print(f"[aviso] Lidas só {info['total_items']} legendas (limite de {MAX_PAGES} páginas); "
              "a série pode estar mais adiante. Use um nome mais específico.")
    if not series:
        print("\nNenhuma série encontrada com esse nome no Legendas.net.")
        if not TMDB_API_KEY:
            print("Dica: configure TMDB_API_KEY para também procurar no TMDB.")
        return 0

    try:
        chosen = choose_series(series)
    except (KeyboardInterrupt, EOFError):
        print("\nCancelado.")
        return 130

    # ---- 2) URL do episódio (não depende de haver legendas) e legendas
    tmdb_id = chosen["tmdb_id"]
    url = episode_page_url(tmdb_id, season, episode)
    if url:
        print(f"\nURL do episódio: {url}")
    else:
        print("\n[aviso] Informe temporada e episódio para obter a URL do episódio.")

    try:
        ep = episode_for_series(client, tmdb_id, season, episode)
    except (LegendasError, ValueError, requests.RequestException) as exc:
        print(f"Erro ao buscar as legendas: {exc}", file=sys.stderr)
        return 1

    items = ep["items"]
    if ep["note"]:
        print(f"[aviso] {ep['note']}")
    if not items:
        print("\nNenhuma legenda encontrada para essa série/episódio.")
        return 0

    print(f"\n{len(items)} legenda(s).")
    links = [build_links(i) for i in items]
    try:
        chosen_item = choose_item(items, links)
        if input("\nSalvar os links em JSON para usar em outra aplicação? (s/N): "
                 ).strip().lower() in ("s", "sim", "y"):
            out = Path(DEST_DIR) / "links.json"
            out.parent.mkdir(parents=True, exist_ok=True)
            out.write_text(json.dumps(links, indent=2, ensure_ascii=False), encoding="utf-8")
            print(f"Links salvos em: {out}")
    except (KeyboardInterrupt, EOFError):
        print("\nCancelado.")
        return 130

    if chosen_item is None:
        return 0

    print(f"\nBaixando: {chosen_item.get('name')} - {chosen_item.get('release_name')}")
    try:
        path = client.download_tv(chosen_item, dest_dir=DEST_DIR)
        print(f"Legenda salva em: {path}")
    except (LegendasError, requests.RequestException) as exc:
        print(f"Erro no download: {exc}", file=sys.stderr)
        return 1

    return 0


if __name__ == "__main__":
    sys.exit(main())
