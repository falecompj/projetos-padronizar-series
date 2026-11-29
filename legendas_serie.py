# -*- coding: utf-8 -*-
"""Busca de legendas no Legendas.net (API v1) usando SO a biblioteca padrao (sem 'requests').

Usado pela aba 'Legendas' do padronizar_nomes_gui.py: o nome da serie vem das pastas dos grupos,
nada e digitado. Credenciais no .env (as mesmas do projeto Legendas):
LEGENDAS_EMAIL e LEGENDAS_SENHA."""
import io
import json
import os
import re
import time
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
import zipfile

SITE = 'https://legendas.net'
BASE = SITE + '/api/v1'
# o urllib se apresenta como 'Python-urllib' e alguns servidores respondem 403 a isso; o projeto Legendas
# usa 'requests', que passa. Um User-Agent comum resolve.
USER_AGENT = 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120 Safari/537.36'
PAUSA = 2.3            # s entre requisicoes (limite da API: busca 30/min)
MAX_PAGINAS_SERIE = 4  # paginas lidas ao procurar a serie pelo nome (25 legendas cada)


class LegendasErro(Exception):
    pass


def _norm(txt):
    txt = unicodedata.normalize('NFKD', txt or '').encode('ascii', 'ignore').decode()
    return re.sub(r'[^a-z0-9]+', '', txt.lower())


def _id(item):
    try:
        return int(item.get('id'))
    except (TypeError, ValueError):
        return 0


CAMPOS_DATA = ('created_at', 'uploaded_at', 'updated_at', 'upload_date', 'date', 'data', 'created', 'uploaded')


def data_envio(item):
    """Data de envio (AAAA-MM-DD) se a API trouxer algum campo de data; senao ''."""
    for c in CAMPOS_DATA:
        v = item.get(c)
        if isinstance(v, str) and len(v) >= 10 and v[:4].isdigit():
            return v[:10]
    return ''


class Cliente:
    def __init__(self, email, senha):
        self.email, self.senha = email, senha
        self.token, self.expira, self._ultimo = None, 0.0, 0.0

    def _pausa(self):
        falta = PAUSA - (time.time() - self._ultimo)
        if falta > 0:
            time.sleep(falta)
        self._ultimo = time.time()

    def _http(self, metodo, url, corpo=None, auth=True, aceita='application/json'):
        for tentativa in range(3):
            self._pausa()
            hdr = {'Accept': aceita, 'User-Agent': USER_AGENT}
            dados = None
            if corpo is not None:
                dados = json.dumps(corpo).encode()
                hdr['Content-Type'] = 'application/json'
            if auth:
                if not self.token or time.time() >= self.expira:
                    self.login()
                hdr['Authorization'] = 'Bearer ' + self.token
            req = urllib.request.Request(url, data=dados, headers=hdr, method=metodo)
            try:
                with urllib.request.urlopen(req, timeout=40) as r:
                    return r.read(), r.headers.get('Content-Type', '')
            except urllib.error.HTTPError as e:
                if e.code == 401 and auth and tentativa == 0:
                    self.token = None
                    continue
                if e.code == 429:
                    time.sleep(10 * (tentativa + 1))
                    continue
                raise LegendasErro(f'HTTP {e.code} em {url.split("?")[0]}')
            except urllib.error.URLError as e:
                raise LegendasErro(f'sem conexao: {e.reason}')
        raise LegendasErro('muitas tentativas (limite de requisicoes?)')

    def login(self):
        corpo, _ = self._http('POST', BASE + '/login', {'email': self.email, 'password': self.senha}, auth=False)
        tok = json.loads(corpo).get('access_token')
        if not tok:
            raise LegendasErro('login sem token')
        self.token, self.expira = tok, time.time() + 3600 - 60

    def buscar(self, pagina=1, **filtros):
        params = {k: v for k, v in filtros.items() if v is not None}
        params.update(page=pagina, per_page=25)
        corpo, _ = self._http('GET', BASE + '/search/tv?' + urllib.parse.urlencode(params))
        dados = json.loads(corpo)
        itens = dados.get('tv_shows') if isinstance(dados, dict) else dados
        return (itens or []), bool(isinstance(dados, dict) and dados.get('has_more'))

    def achar_serie(self, nome):
        """tmdb_id da serie com esse nome (sem acentos/pontuacao); None se nao achar com seguranca."""
        alvo, contagem, nomes = _norm(nome), {}, {}
        for pag in range(1, MAX_PAGINAS_SERIE + 1):
            itens, mais = self.buscar(pagina=pag, name=nome)
            for it in itens:
                tid = it.get('tmdb_id')
                if tid is None:
                    continue
                contagem[tid] = contagem.get(tid, 0) + 1
                nomes[tid] = it.get('name') or ''
            if any(_norm(nomes[t]) == alvo for t in contagem) or not mais:
                break
        exatas = [t for t in contagem if _norm(nomes[t]) == alvo]
        return max(exatas, key=lambda t: contagem[t]) if exatas else None

    def legendas_da_serie(self, tmdb_id, paginas=3):
        """Legendas mais recentes da serie (ids maiores = enviadas depois), mais novas primeiro."""
        todas = []
        for pag in range(1, paginas + 1):
            itens, mais = self.buscar(pagina=pag, tmdb_id=tmdb_id)
            todas.extend(i for i in itens if i.get('path') and i.get('season') is not None and i.get('episode') is not None)
            if not mais:
                break
        return sorted(todas, key=lambda i: _id(i), reverse=True)

    def legendas_do_episodio(self, tmdb_id, temporada, episodio):
        itens, _ = self.buscar(tmdb_id=tmdb_id, tv_season=temporada, tv_episode=episodio)
        return [i for i in itens if i.get('season') == temporada and i.get('episode') == episodio and i.get('path')]

    def baixar_srt(self, item, destino_srt):
        """Baixa a legenda e grava como destino_srt (extrai de .zip)."""
        corpo, tipo = self._http('GET', SITE + item['path'], aceita='text/plain')
        if 'json' in tipo.lower():
            raise LegendasErro('a API devolveu aviso em vez do arquivo (cota diaria?)')
        if corpo[:2] == b'PK':
            with zipfile.ZipFile(io.BytesIO(corpo)) as z:
                srts = [n for n in z.namelist() if n.lower().endswith('.srt')]
                if not srts:
                    raise LegendasErro('zip sem .srt')
                corpo = z.read(srts[0])
        elif corpo[:4] == b'Rar!':
            raise LegendasErro('legenda em .rar (nao suportado)')
        os.makedirs(os.path.dirname(destino_srt), exist_ok=True)
        with open(destino_srt, 'wb') as f:
            f.write(corpo)
        return destino_srt


def credenciais(lista_env):
    """(email, senha) das variaveis de ambiente ou dos dicts de .env informados."""
    def pega(chave):
        v = os.environ.get(chave)
        for d in lista_env:
            v = v or d.get(chave)
        return v or ''
    return pega('LEGENDAS_EMAIL'), pega('LEGENDAS_SENHA')
