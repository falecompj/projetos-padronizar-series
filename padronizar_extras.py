"""Logica extra do Padronizar series (SEM tkinter, so biblioteca padrao): calendario de lancamentos (TMDB),
Jellyfin (atualizar biblioteca e ler o que ja foi visto), ajuste de sincronia de legenda (.srt), painel por serie
(proximo episodio, episodios faltando, alertas), qualidade dos arquivos (duplicados, ja vistos no disco),
estatisticas e uso de disco.

Chaves e enderecos ficam no .env (nada fixo no codigo):
  TMDB_API_KEY            chave (v3) ou token de leitura (v4, comeca com eyJ) do themoviedb.org - gratis
  JELLYFIN_URL            ex.: http://localhost:8096
  JELLYFIN_API_KEY        Painel do Jellyfin > Chaves de API
  JELLYFIN_USUARIO        usuario do Jellyfin que assiste ("Eu")
  JELLYFIN_USUARIO_ESPOSA (opcional) usuario da esposa: em "Eu e Esposa" so conta como visto se os dois viram
  SUBDL_API_KEY           chave do subdl.com (segunda fonte de legendas, quando o Legendas.net nao tem)
  SUBDL_IDIOMAS           (opcional) codigo(s) de idioma do SubDL, padrao BR_PT (veja "Testar SubDL" em Automacoes)
"""
import io
import zipfile
import json
import os
import re
import shutil
import time
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
from collections import Counter
from datetime import datetime, date, timedelta, timezone

import padronizar_db as pdb

USER_AGENT = 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120 Safari/537.36'
VIDEOS = ('.mkv', '.mp4', '.avi')
LEGENDAS = ('.srt', '.ass', '.sub', '.idx')


class ErroExterno(Exception):
    pass


def norm(txt):
    txt = unicodedata.normalize('NFKD', txt or '').encode('ascii', 'ignore').decode()
    return re.sub(r'[^a-z0-9]+', '', txt.lower())


def chave_serie(nome):
    """Chave para casar o nome da pasta com o do Jellyfin: sem acento, pontuacao nem ano final ('Chicago Fire (2012)' = 'Chicago Fire')."""
    return norm(re.sub(r'\s*[\(\[]\d{4}[\)\]]\s*$', '', nome or ''))


def pega_env(lista_env, chave):
    v = os.environ.get(chave)
    for d in lista_env:
        v = v or d.get(chave)
    return (v or '').strip()


def se_txt(t, e):
    return f'S{int(t):02d}E{int(e):02d}'


def data_br(iso):
    """'2026-12-05' -> '05/12/2026' ('' se nao for data)."""
    try:
        return datetime.strptime((iso or '')[:10], '%Y-%m-%d').strftime('%d/%m/%Y')
    except ValueError:
        return ''


def _data(iso):
    try:
        return datetime.strptime((iso or '')[:10], '%Y-%m-%d').date()
    except ValueError:
        return None


def tamanho_humano(n):
    n = float(n or 0)
    for un in ('B', 'KB', 'MB', 'GB', 'TB'):
        if n < 1024 or un == 'TB':
            return f'{n:.0f} {un}' if un == 'B' else f'{n:.1f} {un}'
        n /= 1024


# ------------------------------------------------------------------ HTTP
def _http_json(url, headers=None, metodo='GET', corpo=None, timeout=25):
    hdr = {'Accept': 'application/json', 'User-Agent': USER_AGENT}
    hdr.update(headers or {})
    req = urllib.request.Request(url, data=corpo, headers=hdr, method=metodo)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            bruto = r.read()
    except urllib.error.HTTPError as e:
        raise ErroExterno(f'HTTP {e.code} em {url.split("?")[0]}')
    except urllib.error.URLError as e:
        raise ErroExterno(f'sem conexao: {e.reason}')
    except OSError as e:
        raise ErroExterno(f'falha de rede: {e}')
    if not bruto:
        return None
    try:
        return json.loads(bruto)
    except ValueError:
        raise ErroExterno('resposta que nao e JSON (endereco errado?)')


def _http_bytes(url, headers=None, timeout=60):
    hdr = {'User-Agent': USER_AGENT}
    hdr.update(headers or {})
    try:
        with urllib.request.urlopen(urllib.request.Request(url, headers=hdr), timeout=timeout) as r:
            return r.read()
    except urllib.error.HTTPError as e:
        raise ErroExterno(f'HTTP {e.code} em {url.split("?")[0]}')
    except urllib.error.URLError as e:
        raise ErroExterno(f'sem conexao: {e.reason}')
    except OSError as e:
        raise ErroExterno(f'falha de rede: {e}')


# ------------------------------------------------------------------ SubDL (segunda fonte de legendas pt-BR)
SUBDL = 'https://api.subdl.com/api/v1/subtitles'
SUBDL_DL = 'https://dl.subdl.com'


def subdl_cfg(lista_env):
    """dict(chave, idiomas) ou None se faltar SUBDL_API_KEY no .env."""
    chave = pega_env(lista_env, 'SUBDL_API_KEY')
    if not chave:
        return None
    return {'chave': chave, 'idiomas': pega_env(lista_env, 'SUBDL_IDIOMAS') or 'BR_PT'}


def _subdl(cfg, **params):
    params['api_key'] = cfg['chave']
    d = _http_json(SUBDL + '?' + urllib.parse.urlencode(params), {'x-api-key': cfg['chave']}, timeout=30)
    if not isinstance(d, dict):
        raise ErroExterno('resposta inesperada do SubDL')
    if d.get('status') is False:
        msg = str(d.get('error') or d.get('message') or 'erro')
        if any(x in msg.lower() for x in ('find', 'found', 'no result', 'not exist')):
            return {'subtitles': [], 'results': []}
        raise ErroExterno(f'SubDL: {msg}')
    return d


def subdl_procurar(cfg, nome, tmdb_id, temporada, episodio):
    """Legendas do episodio no SubDL: [{release_name, url, ...}] (so as do episodio, nao pacotes de temporada)."""
    params = {'type': 'tv', 'season_number': int(temporada), 'episode_number': int(episodio),
              'languages': cfg['idiomas'], 'subs_per_page': 30}
    if tmdb_id:
        params['tmdb_id'] = int(tmdb_id)
    else:
        params['film_name'] = nome
    d = _subdl(cfg, **params)
    saida = []
    for s_ in d.get('subtitles') or []:
        if not s_.get('url') or s_.get('full_season'):
            continue
        if s_.get('season') not in (None, int(temporada)) or s_.get('episode') not in (None, int(episodio)):
            continue
        saida.append(s_)
    return saida


def subdl_baixar(cfg, item, destino_srt, episodio=None):
    """Baixa a legenda do SubDL (zip) e grava o .srt em destino_srt."""
    url = item['url'] if item['url'].startswith('http') else SUBDL_DL + item['url']
    corpo = _http_bytes(url, {'x-api-key': cfg['chave']})
    if corpo[:2] == b'PK':
        with zipfile.ZipFile(io.BytesIO(corpo)) as z:
            srts = [n for n in z.namelist() if n.lower().endswith('.srt')]
            if not srts:
                raise ErroExterno('zip do SubDL sem .srt')
            if episodio and len(srts) > 1:
                alvo = se_txt(*episodio).lower()
                srts = [n for n in srts if alvo in n.lower()] or srts
            corpo = z.read(srts[0])
    elif corpo[:1] in (b'{', b'<'):
        raise ErroExterno('o SubDL devolveu um aviso em vez do arquivo (limite diario?)')
    os.makedirs(os.path.dirname(destino_srt), exist_ok=True)
    with open(destino_srt, 'wb') as f:
        f.write(corpo)
    return destino_srt


def testar_subdl(cfg):
    """Confere a chave e descobre qual codigo o SubDL usa para portugues do Brasil (campo available_languages)."""
    d = _subdl(cfg, tmdb_id=1396, type='tv', season_number=1, episode_number=1, subs_per_page=1)
    achados = []
    for r in d.get('results') or []:
        for l in r.get('available_languages') or []:
            if 'brazil' in (l.get('name') or '').lower() or (l.get('code') or '').upper() in ('BR_PT', 'PT-BR', 'BR'):
                achados.append(f"{l.get('code')} ({l.get('name')}, {l.get('count')} legendas)")
    for l in d.get('available_languages') or []:
        if 'brazil' in (l.get('name') or '').lower():
            achados.append(f"{l.get('code')} ({l.get('name')}, {l.get('count')} legendas)")
    n = len(subdl_procurar(cfg, 'Breaking Bad', 1396, 1, 1))
    txt = f"SubDL: chave valida. Idioma configurado: {cfg['idiomas']} ({n} legenda(s) de Breaking Bad S01E01)."
    if achados:
        txt += ' Codigo(s) de portugues do Brasil informado(s) pelo SubDL: ' + '; '.join(dict.fromkeys(achados)) + '.'
    elif n == 0:
        txt += ' Nenhuma legenda nesse idioma: confira o codigo em SUBDL_IDIOMAS no .env.'
    return txt


# ------------------------------------------------------------------ TMDB (calendario de lancamentos)
TMDB = 'https://api.themoviedb.org/3'


def tmdb_chave(lista_env):
    return pega_env(lista_env, 'TMDB_API_KEY')


def _tmdb(caminho, chave, **params):
    hdr = {}
    if chave.startswith('eyJ'):                 # token de leitura (v4)
        hdr['Authorization'] = 'Bearer ' + chave
    else:
        params['api_key'] = chave
    return _http_json(TMDB + caminho + '?' + urllib.parse.urlencode(params), hdr)


# ---- conta do TMDB (escrita): favorito, watchlist, nota e listas. Precisa autorizar a conta uma vez (fluxo v4).
TMDB4 = 'https://api.themoviedb.org/4'


def tmdb_token_app(lista_env):
    """Token de leitura da API (comeca com eyJ): TMDB_READ_TOKEN no .env, ou o proprio TMDB_API_KEY se ja for esse token."""
    t = pega_env(lista_env, 'TMDB_READ_TOKEN')
    if t:
        return t
    k = tmdb_chave(lista_env)
    return k if k.startswith('eyJ') else ''


def _tmdb_envio(url, chave=None, bearer=None, corpo=None, metodo='POST', **params):
    hdr = {'Content-Type': 'application/json;charset=utf-8'}
    if bearer:
        hdr['Authorization'] = 'Bearer ' + bearer
    elif chave and chave.startswith('eyJ'):
        hdr['Authorization'] = 'Bearer ' + chave
    elif chave:
        params['api_key'] = chave
    if params:
        url += ('&' if '?' in url else '?') + urllib.parse.urlencode(params)
    return _http_json(url, hdr, metodo, json.dumps(corpo).encode('utf-8') if corpo is not None else None)


def tmdb_conta_pedir(token_app):
    """1o passo: (request_token, endereco que o usuario abre no navegador para autorizar)."""
    r = _tmdb_envio(TMDB4 + '/auth/request_token', bearer=token_app, corpo={}) or {}
    rt = r.get('request_token')
    if not rt:
        raise ErroExterno('o TMDB nao devolveu o pedido de autorizacao')
    return rt, 'https://www.themoviedb.org/auth/access?request_token=' + rt


def tmdb_conta_confirmar(token_app, request_token):
    """2o passo (depois de autorizar no site): token do usuario (v4)."""
    r = _tmdb_envio(TMDB4 + '/auth/access_token', bearer=token_app, corpo={'request_token': request_token}) or {}
    if not r.get('access_token'):
        raise ErroExterno('autorizacao nao concluida (clique em "Aprovar" no site do TMDB e tente de novo)')
    return r['access_token']


def tmdb_conta_sessao(chave, token_usuario):
    """(session_id, id da conta) para os metodos v3 (favorito, watchlist, nota)."""
    r = _tmdb_envio(TMDB + '/authentication/session/convert/4', chave=chave, corpo={'access_token': token_usuario}) or {}
    sess = r.get('session_id')
    if not sess:
        raise ErroExterno('nao consegui abrir a sessao da conta')
    conta = _tmdb('/account', chave, session_id=sess) or {}
    return sess, conta.get('id')


def tmdb_estado_serie(chave, sess, tid):
    """{'favorito': bool, 'watchlist': bool, 'nota': float|None} da sua conta para a serie."""
    r = _tmdb(f'/tv/{tid}/account_states', chave, session_id=sess) or {}
    nota = r.get('rated')
    return {'favorito': bool(r.get('favorite')), 'watchlist': bool(r.get('watchlist')),
            'nota': nota.get('value') if isinstance(nota, dict) else None}


def tmdb_marcar(chave, sess, conta, tid, quem, ligar):
    """quem = 'favorite' ou 'watchlist'."""
    _tmdb_envio(f'{TMDB}/account/{conta}/{quem}', chave=chave, session_id=sess,
                corpo={'media_type': 'tv', 'media_id': int(tid), quem: bool(ligar)})


def tmdb_dar_nota(chave, sess, tid, valor):
    """valor 0.5-10; None apaga a sua nota."""
    if valor is None:
        _tmdb_envio(f'{TMDB}/tv/{tid}/rating', chave=chave, session_id=sess, metodo='DELETE')
    else:
        v = float(valor)
        if not 0.5 <= v <= 10:
            raise ValueError('A nota vai de 0,5 a 10.')
        _tmdb_envio(f'{TMDB}/tv/{tid}/rating', chave=chave, session_id=sess, corpo={'value': v})


def tmdb_lista_criar(token_usuario, nome):
    r = _tmdb_envio(TMDB4 + '/list', bearer=token_usuario, corpo={
        'name': nome, 'description': 'Criada pelo Controle de series', 'iso_639_1': 'pt', 'iso_3166_1': 'BR', 'public': False}) or {}
    if not r.get('id'):
        raise ErroExterno('nao consegui criar a lista no TMDB')
    return r['id']


def tmdb_lista_add(token_usuario, lista_id, tids):
    _tmdb_envio(f'{TMDB4}/list/{lista_id}/items', bearer=token_usuario,
                corpo={'items': [{'media_type': 'tv', 'media_id': int(t)} for t in tids]})


def testar_tmdb(chave):
    _tmdb('/configuration', chave)
    return 'TMDB: chave valida.'


def tmdb_achar_serie(nome, chave):
    """Codigo TMDB da serie cujo nome (sem acentos/pontuacao) e igual ao procurado; None se nao achar com seguranca."""
    m = re.search(r'\s*[\(\[]\s*((?:19|20)\d{2})\s*[\)\]]\s*$', nome)      # "Robin Hood (2025)": o ano separa series de mesmo nome
    ano = m.group(1) if m else None
    base = nome[:m.start()].strip() if m else nome
    alvo = norm(base)
    dados = _tmdb('/search/tv', chave, query=base) or {}
    iguais = [r for r in dados.get('results') or [] if alvo in (norm(r.get('name')), norm(r.get('original_name')))]
    if ano:
        do_ano = [r for r in iguais if (r.get('first_air_date') or '')[:4] == ano]
        iguais = do_ano or iguais
    if not iguais:
        return None
    # varias com o mesmo nome (ex.: "FBI", "Trinity"): fica a mais recente, que costuma ser a que ainda esta no ar
    iguais.sort(key=lambda r: r.get('first_air_date') or '', reverse=True)
    return iguais[0].get('id')


def tmdb_nome_pt(nome, chave):
    """Nome em portugues (TMDB pt-BR) da serie que o arquivo chama pelo nome em ingles, ex.: 'Law and Order Toronto Criminal Intent' ->
    'Lei & Ordem Toronto Intencao Criminal'. Ignora '&'/'and' e pontuacao ao comparar. None se nao achar com seguranca."""
    m = re.search(r'\s*[\(\[]\s*((?:19|20)\d{2})\s*[\)\]]\s*$', nome)
    ano = m.group(1) if m else None
    base = nome[:m.start()].strip() if m else nome

    def limpa(t):
        return norm(re.sub(r'\band\b|&', ' ', (t or '').lower()))
    alvo = limpa(base)
    dados = _tmdb('/search/tv', chave, query=base, language='pt-BR') or {}
    iguais = [r for r in dados.get('results') or [] if alvo in (limpa(r.get('name')), limpa(r.get('original_name')))]
    if ano:
        iguais = [r for r in iguais if (r.get('first_air_date') or '')[:4] == ano] or iguais
    if not iguais:
        return None
    iguais.sort(key=lambda r: r.get('first_air_date') or '', reverse=True)
    return iguais[0].get('name') or None


def tmdb_temporadas(tid, chave):
    """[{'t': n, 'eps': [(episodio, 'AAAA-MM-DD' ou '')]}] das temporadas 1..N (sem especiais) de uma serie."""
    d = _tmdb(f'/tv/{int(tid)}', chave) or {}
    saida = []
    for t in d.get('seasons') or []:
        n = t.get('season_number')
        if not n:
            continue
        sd = _tmdb(f'/tv/{int(tid)}/season/{int(n)}', chave) or {}
        eps = [(x.get('episode_number'), x.get('air_date') or '') for x in sd.get('episodes') or [] if x.get('episode_number')]
        if not eps:
            eps = [(i, '') for i in range(1, int(t.get('episode_count') or 0) + 1)]
        saida.append({'t': int(n), 'eps': eps})
    return saida


def tmdb_info(tid, chave):
    """{'situacao', 'ult': {data,t,e}|None, 'prox': {data,t,e}|None} de uma serie."""
    d = _tmdb(f'/tv/{int(tid)}', chave) or {}

    def ep(x):
        if not x:
            return None
        return {'data': x.get('air_date') or '', 't': x.get('season_number'), 'e': x.get('episode_number')}
    return {'situacao': d.get('status') or '', 'ult': ep(d.get('last_episode_to_air')), 'prox': ep(d.get('next_episode_to_air'))}


def atualizar_calendario(banco, nomes, chave, estado, parar=None, progresso=None):
    """Consulta o TMDB de cada serie e grava na tabela calendario. `estado` = legendas_estado (codigo TMDB compartilhado
    com a aba Legendas). Devolve (atualizadas, erros[(nome, texto)], novos_estados {chave: dict})."""
    ok, erros, novos = 0, [], {}
    for n, nome in enumerate(nomes, 1):
        if parar and parar():
            break
        if progresso:
            progresso(n, len(nomes), nome)
        try:
            est = estado.setdefault(nome.lower(), {})
            tid = est.get('tmdb') or tmdb_achar_serie(nome, chave)
            if not tid:
                erros.append((nome, 'serie nao encontrada no TMDB'))
                continue
            if est.get('tmdb') != tid:
                est['tmdb'] = tid
                novos[nome.lower()] = est
            info = tmdb_info(tid, chave)
            pdb.gravar_calendario(banco, nome, tid, info['situacao'], info['ult'], info['prox'])
            ok += 1
        except ErroExterno as e:
            erros.append((nome, str(e)))
            if 'HTTP 401' in str(e):          # chave recusada: nao adianta continuar
                break
    return ok, erros, novos


def tmdb_pais(envs):
    """Pais (2 letras) para 'onde assistir' (TMDB_PAIS no .env; padrao BR)."""
    p = pega_env(envs, 'TMDB_PAIS').upper()
    return p if re.match(r'^[A-Z]{2}$', p) else 'BR'


def provedores_curtos(texto, maximo=3):
    """Limpa a lista de streaming para exibir: tira as variantes "... Amazon Channel", "... Apple TV channel" e "with Ads",
    junta repetidos e mostra so os `maximo` primeiros ("A, B, C +2")."""
    vistos, saida = set(), []
    for nome in (texto.split(', ') if isinstance(texto, str) else list(texto or [])):
        nome = nome.strip()
        if not nome or re.search(r'(amazon|apple tv|roku|youtube)[a-z ]*channel$', nome, re.I):
            continue
        gratis = nome.endswith('(gratis)')
        base = re.sub(r'\s*(basic|standard|premium)?\s*with ads\s*(\(gratis\))?$', '', nome, flags=re.I).strip()
        base = base[:-len('(gratis)')].strip() if base.endswith('(gratis)') else base
        if base.lower() in vistos:
            continue
        vistos.add(base.lower())
        saida.append(base + (' (gratis)' if gratis else ''))
    extra = len(saida) - maximo
    return ', '.join(saida[:maximo]) + (f' +{extra}' if extra > 0 else '')


def tmdb_provedores(tid, chave, pais='BR'):
    """Onde assistir no pais: assinatura (flatrate) e gratis/com anuncios. Dados do JustWatch via TMDB (mostrar a atribuicao).
    Devolve lista de nomes ('Pluto (gratis)' para os gratuitos)."""
    r = ((_tmdb(f'/tv/{tid}/watch/providers', chave) or {}).get('results') or {}).get(pais) or {}
    nomes = [p.get('provider_name') for p in r.get('flatrate') or [] if p.get('provider_name')]
    for tipo in ('free', 'ads'):
        for p in r.get(tipo) or []:
            n = p.get('provider_name')
            if n and f'{n} (gratis)' not in nomes and n not in nomes:
                nomes.append(f'{n} (gratis)')
    return nomes


def tmdb_id_da_serie(nome, estado, cal, chave):
    est = (estado or {}).get(nome.lower()) or {}
    return est.get('tmdb') or (cal or {}).get(nome.lower(), {}).get('tmdb') or tmdb_achar_serie(nome, chave)


def streaming_velho(atualizado_em, dias=7, agora=None):
    if not atualizado_em:
        return True
    try:
        return (agora or datetime.now()) - datetime.strptime(atualizado_em, '%Y-%m-%dT%H:%M:%S') > timedelta(days=dias)
    except ValueError:
        return True


def atualizar_streaming(banco, nomes, chave, estado, cal, pais='BR', dias=7, parar=None):
    """Atualiza a tabela streaming das series cujo dado tem mais de `dias` dias. Devolve (atualizadas, erros[(nome, texto)])."""
    atual = pdb.ler_streaming(banco)
    ok, erros = 0, []
    for nome in nomes:
        if parar and parar():
            break
        ant = atual.get(nome.lower())
        if ant and ant.get('pais') == pais and not streaming_velho(ant.get('atualizado_em'), dias):
            continue
        try:
            tid = tmdb_id_da_serie(nome, estado, cal, chave)
            if not tid:
                continue
            pdb.gravar_streaming(banco, nome, tid, pais, tmdb_provedores(tid, chave, pais))
            ok += 1
        except ErroExterno as e:
            erros.append((nome, str(e)))
            if 'HTTP 401' in str(e):
                break
    return ok, erros


def ultimo_lancado(c, hoje=None):
    """(temporada, episodio) do ultimo episodio JA LANCADO segundo o calendario (TMDB); None se nao ha calendario.
    Se a data do "proximo" ja passou (calendario velho), o proximo conta como lancado."""
    if not c or c.get('ult_t') is None or c.get('ult_e') is None:
        return None
    hoje = hoje or date.today()
    lim = (c['ult_t'], c['ult_e'])
    if c.get('prox_t') is not None and c.get('prox_e') is not None and c.get('prox_data'):
        d = _data(c['prox_data'])
        if d and d <= hoje:
            lim = max(lim, (c['prox_t'], c['prox_e']))
    return lim


def calendario_velho(cal, horas):
    """True se nao ha calendario ou o mais antigo passou de `horas`."""
    if not cal:
        return True
    limite = datetime.now() - timedelta(hours=horas)
    for r in cal.values():
        try:
            if datetime.strptime(r.get('atualizado_em') or '', '%Y-%m-%dT%H:%M:%S') < limite:
                return True
        except ValueError:
            return True
    return False


# ------------------------------------------------------------------ Jellyfin
def jellyfin_cfg(lista_env):
    """dict(url, chave, usuario, esposa) ou None se faltar URL/chave no .env."""
    url = pega_env(lista_env, 'JELLYFIN_URL').rstrip('/')
    chave = pega_env(lista_env, 'JELLYFIN_API_KEY')
    if not url or not chave:
        return None
    if not re.match(r'^https?://', url, re.I):
        url = 'http://' + url
    return {'url': url, 'chave': chave, 'usuario': pega_env(lista_env, 'JELLYFIN_USUARIO'),
            'esposa': pega_env(lista_env, 'JELLYFIN_USUARIO_ESPOSA')}


def _jf(cfg, metodo, caminho, **params):
    hdr = {'X-Emby-Token': cfg['chave'], 'Authorization': f'MediaBrowser Token="{cfg["chave"]}"'}
    url = cfg['url'] + caminho + ('?' + urllib.parse.urlencode(params) if params else '')
    return _http_json(url, hdr, metodo, timeout=40)


def jellyfin_atualizar_biblioteca(cfg):
    """Pede ao Jellyfin para procurar arquivos novos/removidos (nao espera terminar)."""
    _jf(cfg, 'POST', '/Library/Refresh')


def jellyfin_series_orfas(cfg, pasta, maximo=5):
    """Series que o Jellyfin ainda lista mas cuja PASTA nao existe mais em `pasta` (ex.: a ultima foi vista e a pasta foi removida).
    So considera caminhos dentro de `pasta` (o mesmo disco que este programa enxerga) e so quando `pasta` esta acessivel;
    nunca devolve serie cuja pasta ainda existe. Devolve [(id, nome, caminho)] (ate `maximo`)."""
    raiz = os.path.normcase(os.path.abspath(pasta))
    if not os.path.isdir(pasta):
        return []
    uid = _uid(cfg, cfg['usuario'])
    dados = _jf(cfg, 'GET', f'/Users/{uid}/Items', Recursive='true', IncludeItemTypes='Series', Fields='Path',
                EnableTotalRecordCount='false', Limit=5000) or {}
    saida = []
    for it in dados.get('Items') or []:
        p = it.get('Path') or ''
        if not p or not it.get('Id'):
            continue
        pn = os.path.normcase(os.path.abspath(p))
        if not pn.startswith(raiz + os.sep) or pn == raiz or os.path.exists(p):
            continue
        saida.append((it['Id'], it.get('Name') or p, p))
    return saida[:maximo]


def jellyfin_remover_item(cfg, item_id):
    """Tira o item do Jellyfin (use so para o que ja nao existe no disco)."""
    _jf(cfg, 'DELETE', f'/Items/{item_id}')


def jellyfin_usuarios(cfg):
    return [(u.get('Id'), u.get('Name') or '') for u in (_jf(cfg, 'GET', '/Users') or [])]


def jellyfin_marcar_visto(cfg, serie, temporada, episodio, usuarios=None, ids_cache=None):
    """Marca o episodio como visto no Jellyfin para cada usuario de `usuarios` (padrao: JELLYFIN_USUARIO).
    ids_cache = {(chave_serie, t, e): id do episodio} se ja souber; senao procura pelo nome da serie.
    Devolve (marcados[nomes], erros[texto])."""
    usuarios = usuarios or [cfg['usuario']]
    mapa = {n.lower(): i for i, n in jellyfin_usuarios(cfg)}
    marcados, erros = [], []
    eid = (ids_cache or {}).get((chave_serie(serie), int(temporada), int(episodio)))
    for nome in usuarios:
        uid = mapa.get((nome or '').lower())
        if not uid:
            erros.append(f'usuario "{nome}" nao existe no Jellyfin')
            continue
        try:
            id_ep = eid
            if not id_ep:
                for sr in (_jf(cfg, 'GET', f'/Users/{uid}/Items', Recursive='true', IncludeItemTypes='Series',
                               SearchTerm=serie, Limit=20) or {}).get('Items') or []:
                    if chave_serie(sr.get('Name')) != chave_serie(serie):
                        continue
                    for it in (_jf(cfg, 'GET', f"/Shows/{sr['Id']}/Episodes", userId=uid) or {}).get('Items') or []:
                        if it.get('ParentIndexNumber') == int(temporada) and it.get('IndexNumber') == int(episodio):
                            id_ep = it.get('Id')
                            break
                    if id_ep:
                        break
            if not id_ep:
                erros.append(f'{nome}: episodio nao encontrado no Jellyfin')
                continue
            _jf(cfg, 'POST', f'/Users/{uid}/PlayedItems/{id_ep}')
            marcados.append(nome)
        except ErroExterno as e:
            erros.append(f'{nome}: {e}')
    return marcados, erros


def testar_jellyfin(cfg):
    """Texto de situacao: versao do servidor e usuarios."""
    info = _jf(cfg, 'GET', '/System/Info') or {}
    nomes = ', '.join(n for _i, n in jellyfin_usuarios(cfg)) or '(nenhum)'
    return f"Jellyfin {info.get('Version', '?')} ({info.get('ServerName', '')}) - usuarios: {nomes}"


def _vistos_de(cfg, nome_usuario):
    """(basenames em minusculas, {(serie normalizada, temporada, episodio)}) dos episodios que o usuario ja viu."""
    uid = None
    for i, n in jellyfin_usuarios(cfg):
        if n.lower() == nome_usuario.lower():
            uid = i
    if not uid:
        raise ErroExterno(f'usuario "{nome_usuario}" nao existe no Jellyfin')
    dados = _jf(cfg, 'GET', f'/Users/{uid}/Items', Recursive='true', IncludeItemTypes='Episode', Filters='IsPlayed',
                Fields='Path', EnableTotalRecordCount='false', Limit=20000) or {}
    nomes, chaves = set(), set()
    for it in dados.get('Items') or []:
        if it.get('Path'):
            nomes.add(re.split(r'[\\/]', it['Path'])[-1].lower())
        if it.get('SeriesName') and it.get('ParentIndexNumber') is not None and it.get('IndexNumber') is not None:
            chaves.add((norm(it['SeriesName']), int(it['ParentIndexNumber']), int(it['IndexNumber'])))
    return nomes, chaves


def jellyfin_vistos(cfg):
    """{'eu': (nomes, chaves), 'esposa': (nomes, chaves) ou None}"""
    if not cfg['usuario']:
        raise ErroExterno('defina JELLYFIN_USUARIO no .env')
    res = {'eu': _vistos_de(cfg, cfg['usuario']), 'esposa': None}
    if cfg['esposa']:
        res['esposa'] = _vistos_de(cfg, cfg['esposa'])
    return res


# ---- Jellyfin: tudo o que ele sabe sobre as series (copia guardada no banco; a tela le de la)
def _uid(cfg, nome_usuario):
    for i, n in jellyfin_usuarios(cfg):
        if n.lower() == nome_usuario.lower():
            return i
    raise ErroExterno(f'usuario "{nome_usuario}" nao existe no Jellyfin')


def _data_local(iso):
    """'2026-12-08T22:10:00.0000000Z' (UTC) -> '2026-12-08T19:10:00' (hora deste computador). '' se invalida."""
    m = re.match(r'(\d{4}-\d\d-\d\d)T(\d\d:\d\d:\d\d)', iso or '')
    if not m:
        return ''
    try:
        dt = datetime.strptime(f'{m.group(1)}T{m.group(2)}', '%Y-%m-%dT%H:%M:%S')
    except ValueError:
        return ''
    if (iso or '').endswith('Z') or '+' in iso[10:] or '-' in iso[10:]:
        dt = dt.replace(tzinfo=timezone.utc).astimezone().replace(tzinfo=None)
    return dt.strftime('%Y-%m-%dT%H:%M:%S')


def jellyfin_snapshot(cfg):
    """O que o Jellyfin sabe do usuario JELLYFIN_USUARIO. Devolve dict:
    series   [{serie, id, favorita, situacao, ano, nota, generos, poster_tag}]
    episodios [{serie, temporada, episodio, id, visto, plays, ultima (data local), posicao (s), duracao (s), estreia, legendas, arquivo}]
    proximos [{serie, temporada, episodio, estreia}]   (episodios que ainda vao estrear)
    scan     texto sobre a atualizacao da biblioteca ('' se parada)"""
    if not cfg.get('usuario'):
        raise ErroExterno('defina JELLYFIN_USUARIO no .env')
    uid = _uid(cfg, cfg['usuario'])
    series, episodios, proximos = [], [], []
    d = _jf(cfg, 'GET', f'/Users/{uid}/Items', Recursive='true', IncludeItemTypes='Series',
            Fields='Genres,CommunityRating,ProductionYear,Status', EnableTotalRecordCount='false', Limit=5000) or {}
    for it in d.get('Items') or []:
        ud = it.get('UserData') or {}
        series.append({'serie': it.get('Name') or '', 'id': it.get('Id'), 'favorita': bool(ud.get('IsFavorite')),
                       'situacao': it.get('Status') or '', 'ano': it.get('ProductionYear'), 'nota': it.get('CommunityRating'),
                       'generos': ', '.join(it.get('Genres') or []), 'poster_tag': (it.get('ImageTags') or {}).get('Primary') or ''})
    d = _jf(cfg, 'GET', f'/Users/{uid}/Items', Recursive='true', IncludeItemTypes='Episode',
            Fields='Path,PremiereDate,MediaStreams', EnableTotalRecordCount='false', Limit=20000) or {}
    for it in d.get('Items') or []:
        if not it.get('SeriesName') or it.get('ParentIndexNumber') is None or it.get('IndexNumber') is None:
            continue
        ud = it.get('UserData') or {}
        legs = []
        for st in it.get('MediaStreams') or []:
            if st.get('Type') == 'Subtitle':
                rot = (st.get('Language') or 'sem idioma') + (' (externa)' if st.get('IsExternal') else '')
                if rot not in legs:
                    legs.append(rot)
        episodios.append({
            'serie': it['SeriesName'], 'temporada': int(it['ParentIndexNumber']), 'episodio': int(it['IndexNumber']),
            'id': it.get('Id'), 'visto': bool(ud.get('Played')), 'plays': int(ud.get('PlayCount') or 0),
            'ultima': _data_local(ud.get('LastPlayedDate')), 'posicao': int((ud.get('PlaybackPositionTicks') or 0) // 10_000_000),
            'duracao': int((it.get('RunTimeTicks') or 0) // 10_000_000), 'estreia': (it.get('PremiereDate') or '')[:10],
            'legendas': ', '.join(legs), 'arquivo': re.split(r'[\\/]', it.get('Path') or '')[-1]})
    try:
        d = _jf(cfg, 'GET', '/Shows/Upcoming', userId=uid, Limit=300, Fields='PremiereDate') or {}
        for it in d.get('Items') or []:
            if it.get('SeriesName') and it.get('ParentIndexNumber') is not None and it.get('IndexNumber') is not None:
                proximos.append({'serie': it['SeriesName'], 'temporada': int(it['ParentIndexNumber']),
                                 'episodio': int(it['IndexNumber']), 'estreia': (it.get('PremiereDate') or '')[:10]})
    except ErroExterno:
        pass                                                   # versao antiga sem /Shows/Upcoming: segue sem
    return {'series': series, 'episodios': episodios, 'proximos': proximos, 'scan': jellyfin_scan(cfg)}


def jellyfin_scan(cfg):
    """'Atualizando a biblioteca: 45%' enquanto o Jellyfin varre a biblioteca; '' se esta parado ou nao deu para saber."""
    try:
        for t in _jf(cfg, 'GET', '/ScheduledTasks') or []:
            if t.get('Key') == 'RefreshLibrary' and t.get('State') == 'Running':
                pct = t.get('CurrentProgressPercentage')
                return 'Jellyfin atualizando a biblioteca' + (f': {pct:.0f}%' if isinstance(pct, (int, float)) else '')
    except ErroExterno:
        pass
    return ''


def jellyfin_posters(cfg, series, pasta_cache, largura=110, altura=165):
    """Baixa (uma vez) o poster de cada serie para pasta_cache. Devolve {serie em minusculas: caminho do .png}."""
    os.makedirs(pasta_cache, exist_ok=True)
    hdr = {'X-Emby-Token': cfg['chave']}
    saida = {}
    for s in series:
        if not s.get('id') or not s.get('poster_tag'):
            continue
        arq = os.path.join(pasta_cache, f"{s['id']}_{s['poster_tag']}_{largura}.png")
        if not os.path.exists(arq):
            url = (f"{cfg['url']}/Items/{s['id']}/Images/Primary?" +
                   urllib.parse.urlencode({'maxWidth': largura, 'maxHeight': altura, 'format': 'Png', 'tag': s['poster_tag']}))
            try:
                dados = _http_bytes(url, hdr, timeout=30)
            except ErroExterno:
                continue
            if not dados.startswith(b'\x89PNG'):
                continue                                       # o tkinter so le PNG/GIF; outra coisa nao serve
            with open(arq + '.tmp', 'wb') as f:
                f.write(dados)
            os.replace(arq + '.tmp', arq)
        saida[s['serie'].lower()] = arq
    return saida


def tmdb_elenco(tid, chave, maximo=80):
    """Elenco da serie (todas as temporadas) pelo TMDB, na ordem de destaque. Consulta so quando pedido; nada e guardado.
    [{'id','nome','personagem','episodios','foto'}]"""
    d = _tmdb(f'/tv/{int(tid)}/aggregate_credits', chave, language='pt-BR') or {}
    saida = []
    for p in sorted(d.get('cast') or [], key=lambda x: x.get('order', 9999))[:maximo]:
        papeis = sorted(p.get('roles') or [], key=lambda r: -(r.get('episode_count') or 0))
        saida.append({'id': p.get('id'), 'nome': p.get('name') or '?',
                      'personagem': ' / '.join(dict.fromkeys(r.get('character') for r in papeis[:2] if r.get('character'))),
                      'episodios': p.get('total_episode_count') or 0, 'foto': p.get('profile_path') or ''})
    return saida


def redes_sociais(ids, homepage='', pid=None):
    """[(rotulo, url)] a partir do external_ids de uma pessoa do TMDB."""
    yt = (ids.get('youtube_id') or '').strip()
    base = [('Instagram', ids.get('instagram_id'), 'https://www.instagram.com/{}'),
            ('X (Twitter)', ids.get('twitter_id'), 'https://x.com/{}'),
            ('Facebook', ids.get('facebook_id'), 'https://www.facebook.com/{}'),
            ('TikTok', (ids.get('tiktok_id') or '').lstrip('@'), 'https://www.tiktok.com/@{}'),
            ('YouTube', yt, 'https://www.youtube.com/{}' if yt.startswith('@') else 'https://www.youtube.com/channel/{}'),
            ('IMDb', ids.get('imdb_id'), 'https://www.imdb.com/name/{}'),
            ('Wikidata', ids.get('wikidata_id'), 'https://www.wikidata.org/wiki/{}')]
    saida = [(r, u.format(v)) for r, v, u in base if v]
    if homepage:
        saida.append(('Site oficial', homepage))
    if pid:
        saida.append(('TMDB', f'https://www.themoviedb.org/person/{int(pid)}'))
    return saida


def tmdb_pessoa(pid, chave):
    """Ficha de uma pessoa: biografia, nascimento, redes sociais e as series em que atuou. Consulta so quando pedido."""
    d = _tmdb(f'/person/{int(pid)}', chave, language='pt-BR', append_to_response='external_ids,combined_credits') or {}
    bio = (d.get('biography') or '').strip()
    if not bio:                                           # sem texto em portugues: tenta o ingles
        bio = ((_tmdb(f'/person/{int(pid)}', chave, language='en-US') or {}).get('biography') or '').strip()
    nasc, morte = d.get('birthday') or '', d.get('deathday') or ''
    idade = ''
    try:
        n = datetime.strptime(nasc, '%Y-%m-%d').date()
        f = datetime.strptime(morte, '%Y-%m-%d').date() if morte else date.today()
        idade = f.year - n.year - ((f.month, f.day) < (n.month, n.day))
    except ValueError:
        pass
    trabalhos = []
    for c in (d.get('combined_credits') or {}).get('cast') or []:
        if c.get('media_type') != 'tv' or not c.get('name'):
            continue
        trabalhos.append({'nome': c['name'], 'personagem': c.get('character') or '', 'episodios': c.get('episode_count') or 0,
                          'ano': (c.get('first_air_date') or '')[:4]})
    trabalhos.sort(key=lambda x: x['ano'], reverse=True)
    return {'id': d.get('id') or pid, 'nome': d.get('name') or '', 'tambem': ', '.join((d.get('also_known_as') or [])[:4]),
            'nascimento': nasc, 'falecimento': morte, 'idade': idade, 'local': d.get('place_of_birth') or '',
            'area': d.get('known_for_department') or '', 'bio': bio, 'foto': d.get('profile_path') or '',
            'redes': redes_sociais(d.get('external_ids') or {}, d.get('homepage') or '', d.get('id') or pid), 'trabalhos': trabalhos}


def tmdb_id_de_texto(texto):
    """Codigo TMDB a partir de '272418' ou de um link (themoviedb.org/tv/272418-robin-hood?language=pt-BR). None se nao achar."""
    t = (texto or '').strip()
    m = re.search(r'/tv/(\d+)', t) or re.fullmatch(r'\s*(\d{1,9})\s*', t)
    return int(m.group(1)) if m else None


def tmdb_ficha_serie(tid, chave):
    """{'nome','original','ano','situacao','temporadas','episodios'} de uma serie do TMDB (nome em portugues quando houver)."""
    d = _tmdb(f'/tv/{int(tid)}', chave, language='pt-BR') or {}
    if not d.get('name') and not d.get('original_name'):
        raise ErroExterno('serie nao encontrada no TMDB')
    return {'nome': d.get('name') or d.get('original_name'), 'original': d.get('original_name') or '',
            'ano': (d.get('first_air_date') or '')[:4], 'situacao': d.get('status') or '',
            'temporadas': d.get('number_of_seasons') or 0, 'episodios': d.get('number_of_episodes') or 0}


def series_por_canal(grupos, streaming, marcadas=(), ultimos=None):
    """Agrupa as series por canal (streaming). grupos = {chave: (nome, grupo)}; streaming = pdb.ler_streaming.
    Devolve [(canal, [{'chave','serie','grupo','visto','streaming'}...])] do canal com mais series para o com menos;
    uma serie em varios canais aparece em cada um; sem dado fica em 'Sem informacao'."""
    ultimos = ultimos or {}
    por = {}
    for k, (nome, grupo) in grupos.items():
        canais = [c.strip() for c in ext_provedores(((streaming.get(k) or {}).get('provedores')) or '').split(', ') if c.strip()]
        item = {'chave': k, 'serie': nome, 'grupo': grupo, 'visto': ultimos.get(k) or '-', 'streaming': k in marcadas}
        for c in canais or ['Sem informacao']:
            por.setdefault(c, []).append(item)
    for lst in por.values():
        lst.sort(key=lambda x: x['serie'].lower())
    return sorted(por.items(), key=lambda kv: (kv[0] == 'Sem informacao', -len(kv[1]), kv[0].lower()))


def ext_provedores(texto):
    return provedores_curtos(texto, 99)


def tmdb_poster(tid, chave, pasta, largura=110):
    """Poster da serie pelo TMDB, convertido para PNG (o tkinter nao le JPG) e guardado em `pasta` (baixa uma vez).
    Precisa do Pillow (pip install pillow). Devolve o caminho do .png, None se nao houver poster ou se faltar o Pillow."""
    arq = os.path.join(pasta, f'tmdb_{int(tid)}_{largura}.png')
    if os.path.exists(arq):
        return arq
    try:
        from PIL import Image
    except ImportError:
        return None
    d = _tmdb(f'/tv/{int(tid)}', chave, language='pt-BR') or {}
    caminho = d.get('poster_path')
    if not caminho:
        return None
    dados = _http_bytes('https://image.tmdb.org/t/p/w185' + caminho, timeout=30)
    img = Image.open(io.BytesIO(dados)).convert('RGB')
    img = img.resize((largura, max(1, round(img.height * largura / img.width))))
    os.makedirs(pasta, exist_ok=True)
    img.save(arq + '.tmp', format='PNG')
    os.replace(arq + '.tmp', arq)
    return arq


def atualizar_posters_tmdb(nomes, chave, estado, cal, pasta, largura=110):
    """Baixa o poster (TMDB) das series que ainda nao tem. Devolve (baixados, sem_pillow)."""
    try:
        import PIL  # noqa: F401
    except ImportError:
        return 0, True
    novos = 0
    for nome in nomes:
        tid = ((estado or {}).get(nome.lower()) or {}).get('tmdb') or ((cal or {}).get(nome.lower()) or {}).get('tmdb')
        if not tid or os.path.exists(os.path.join(pasta, f'tmdb_{int(tid)}_{largura}.png')):
            continue
        try:
            if tmdb_poster(tid, chave, pasta, largura):
                novos += 1
        except (ErroExterno, OSError, ValueError):
            continue
    return novos, False


def jf_detalhe_episodio(jf_ep):
    """Texto curto para o cartao: em andamento / revisto / legenda. '' se nada a dizer. jf_ep = linha de jf_episodios."""
    if not jf_ep:
        return ''
    partes = []
    pos, dur = jf_ep.get('posicao_seg') or 0, jf_ep.get('duracao_seg') or 0
    if pos > 30 and not jf_ep.get('visto'):
        partes.append(f"Parou em {pos // 60} min" + (f" de {dur // 60}" if dur else ''))
    if (jf_ep.get('plays') or 0) > 1:
        partes.append(f"visto {jf_ep['plays']}x")
    return '  ·  '.join(partes)


def jf_nao_indexados(eps, jf_eps):
    """Episodios da pasta (com video) que o Jellyfin ainda nao conhece. Vazio se o Jellyfin nao devolveu nada (cache vazio)."""
    if not jf_eps:
        return set()
    nomes = {(v.get('arquivo') or '').lower() for v in jf_eps.values()}
    saida = set()      # chaves (chave_serie, temporada, episodio); jf_eps ja vem indexado por chave_serie
    for e in eps:
        if not e.get('tem_video') or e.get('baixando'):
            continue
        videos = [os.path.basename(a).lower() for a in e['arquivos'] if os.path.splitext(a)[1].lower() in VIDEOS]
        if f"{chave_serie(e['serie'])}|{e['temporada']}|{e['episodio']}" in jf_eps or any(v in nomes for v in videos):
            continue
        saida.add((chave_serie(e['serie']), e['temporada'], e['episodio']))
    return saida


def datas_reais_vistos(jf_eps):
    """{(serie minuscula, temporada, episodio): data real} dos episodios que o Jellyfin diz que foram vistos."""
    return {(v['serie'].lower(), v['temporada'], v['episodio']): v['ultima_reproducao'] for v in jf_eps.values()
            if v.get('visto') and v.get('ultima_reproducao')}


def calendario_do_jellyfin(banco, proximos):
    """Completa o calendario (TMDB) com as estreias que o Jellyfin conhece, so nas series SEM proximo episodio la.
    Devolve quantas series foram completadas."""
    cal, n = pdb.ler_calendario(banco), 0
    primeiro = {}
    for p in sorted(proximos, key=lambda x: (x['estreia'], x['temporada'], x['episodio'])):
        primeiro.setdefault(p['serie'].lower(), p)
    for chave, p in primeiro.items():
        c = cal.get(chave) or {}
        if c.get('prox_data') or not p['estreia']:
            continue
        ult = {'data': c.get('ult_data'), 't': c.get('ult_t'), 'e': c.get('ult_e')} if c else None
        pdb.gravar_calendario(banco, p['serie'], c.get('tmdb'), c.get('situacao'), ult,
                              {'data': p['estreia'], 't': p['temporada'], 'e': p['episodio']})
        n += 1
    return n


def vistos_no_jellyfin(eps, vistos):
    """Episodios da biblioteca (com video pronto) que o Jellyfin marcou como vistos. No grupo 'Eu e Esposa', se o
    usuario da esposa foi configurado, so entram os que os DOIS viram."""
    saida = []
    for e in eps:
        if not e.get('tem_video') or e.get('baixando'):
            continue
        videos = [a for a in e['arquivos'] if os.path.splitext(a)[1].lower() in VIDEOS]

        def viu(par):
            nomes, chaves = par
            return any(os.path.basename(v).lower() in nomes for v in videos) or \
                (norm(e['serie']), e['temporada'], e['episodio']) in chaves
        if not viu(vistos['eu']):
            continue
        if vistos['esposa'] and e['grupo'].strip().lower() == 'eu e esposa' and not viu(vistos['esposa']):
            continue
        saida.append(e)
    return saida


# ------------------------------------------------------------------ ajuste de sincronia de legenda (.srt)
_SRT_TEMPO = re.compile(r'(\d{1,2}):(\d{2}):(\d{2})[,.](\d{1,3})')
_SRT_LINHA = re.compile(r'(\d{1,2}:\d{2}:\d{2}[,.]\d{1,3})(\s*-->\s*)(\d{1,2}:\d{2}:\d{2}[,.]\d{1,3})')


def _ler_srt(caminho):
    """(texto, codificacao) - tenta UTF-8 (com/sem BOM) e depois ANSI do Windows."""
    with open(caminho, 'rb') as f:
        dados = f.read()
    if dados.startswith(b'\xef\xbb\xbf'):
        return dados.decode('utf-8-sig'), 'utf-8-sig'
    for enc in ('utf-8', 'cp1252'):
        try:
            return dados.decode(enc), enc
        except UnicodeDecodeError:
            pass
    return dados.decode('latin-1'), 'latin-1'


def _para_ms(txt):
    m = _SRT_TEMPO.match(txt)
    h, mi, s, ms = int(m.group(1)), int(m.group(2)), int(m.group(3)), int(m.group(4).ljust(3, '0'))
    return ((h * 60 + mi) * 60 + s) * 1000 + ms


def _de_ms(total):
    total = max(0, int(total))
    h, resto = divmod(total, 3600000)
    mi, resto = divmod(resto, 60000)
    s, ms = divmod(resto, 1000)
    return f'{h:02d}:{mi:02d}:{s:02d},{ms:03d}'


def primeira_fala(caminho):
    """(tempo de inicio 'HH:MM:SS,mmm', texto) da primeira fala do .srt; ('', '') se nao achar."""
    texto, _ = _ler_srt(caminho)
    m = _SRT_LINHA.search(texto)
    if not m:
        return '', ''
    resto = texto[m.end():].replace('\r\n', '\n').lstrip('\n')
    return _de_ms(_para_ms(m.group(1))), resto.split('\n\n')[0].strip()


def deslocar_srt(caminho, segundos, pasta_backup):
    """Soma `segundos` (pode ser negativo e fracionado) a todos os tempos do .srt. Guarda a copia original em
    pasta_backup antes. Devolve quantas falas foram ajustadas. Positivo = a legenda aparece MAIS TARDE."""
    if os.path.splitext(caminho)[1].lower() != '.srt':
        raise ValueError('So legendas .srt podem ser ajustadas.')
    delta = int(round(float(segundos) * 1000))
    texto, enc = _ler_srt(caminho)
    novo, n = _SRT_LINHA.subn(
        lambda m: _de_ms(_para_ms(m.group(1)) + delta) + m.group(2) + _de_ms(_para_ms(m.group(3)) + delta), texto)
    if not n:
        raise ValueError('Nao parece uma legenda .srt (nenhum tempo encontrado).')
    os.makedirs(pasta_backup, exist_ok=True)
    shutil.copy2(caminho, os.path.join(pasta_backup, datetime.now().strftime('%Y%m%d-%H%M%S_') + os.path.basename(caminho)))
    with open(caminho, 'wb') as f:
        f.write(novo.encode(enc))
    return n


# ------------------------------------------------------------------ painel por serie
def faltantes(lst, vt):
    """Episodios que faltam entre o proximo a ver e o ultimo que esta na pasta.
    lst = episodios (com video) da serie; vt = (temporada, episodio) do ultimo visto ou None."""
    por_t = {}
    for x in lst:
        por_t.setdefault(x['temporada'], set()).add(x['episodio'])
    saida = []
    for t in sorted(por_t):
        es = por_t[t]
        if vt and t < vt[0]:
            continue                                    # temporada ja vista: o que sobrou e resto, nao falta
        if vt and t == vt[0]:
            ini = vt[1] + 1
        elif not vt and t == min(por_t):
            ini = min(es)                               # sem historico: comeca no primeiro que tem
        else:
            ini = 1
        saida += [(t, n) for n in range(ini, max(es) + 1) if n not in es]
    return saida[:60]


ENCERRADA = ('ended', 'canceled', 'cancelled')


CAT_ASSISTIR, CAT_EM_DIA, CAT_ENCERRADAS, CAT_PAUSADAS = 'Para assistir', 'Em dia', 'Encerradas', 'Pausadas / abandonadas'
CATEGORIAS = (CAT_ASSISTIR, CAT_EM_DIA, CAT_ENCERRADAS, CAT_PAUSADAS)


def montar_painel(series, eps, info, cal, ultimos, hoje=None, ativas=(), streaming=(), contagens=None):
    """Uma linha por serie. series = {chave: (nome, grupo)}; eps = listar_biblioteca; info = series_info;
    cal = calendario; ultimos = ler_ultimos_vistos. Cada linha: dict com
    serie, grupo, status, nota, obs, na_fila, visto, proximo, faltando, lanca, alerta, tag."""
    hoje = hoje or date.today()
    por_serie = {}
    for e in eps:
        if e.get('tem_video'):
            por_serie.setdefault(e['serie'].lower(), []).append(e)
    linhas = []
    for k, (nome, grupo) in series.items():
        lst = sorted(por_serie.get(k, []), key=lambda x: (x['temporada'], x['episodio']))
        meta = info.get(k) or {}
        status = meta.get('status') or 'acompanhando'
        v = ultimos.get(k)
        vt = (v['s'], v['e']) if v else None
        prontos = [x for x in lst if not x['baixando']]
        a_ver = [x for x in prontos if vt is None or (x['temporada'], x['episodio']) > vt]
        prox = a_ver[0] if a_ver else None
        faltando = faltantes(lst, vt)
        c = cal.get(k)
        encerrada = bool(c) and (c.get('situacao') or '').lower() in ENCERRADA and k not in ativas
        lanca, alerta, tag = '', '', ''
        novo = None
        if c and c.get('ult_t') is not None and c.get('ult_e') is not None:
            aired = (c['ult_t'], c['ult_e'])
            tenho = max([(x['temporada'], x['episodio']) for x in lst] + ([vt] if vt else []), default=(0, 0))
            if aired > tenho:
                qtd = f" ({aired[1] - tenho[1]} episodios a baixar)" if tenho[0] == aired[0] and aired[1] - tenho[1] > 1 else ''
                novo = (f"EP NOVO (streaming): {se_txt(*aired)} saiu em {data_br(c.get('ult_data'))}" if k in streaming else
                        f"EP NOVO: {se_txt(*aired)} saiu em {data_br(c.get('ult_data'))}, nao esta na pasta{qtd}")
        if c and c.get('prox_t') is not None and c.get('prox_data'):
            d = _data(c['prox_data'])
            dd = (d - hoje).days if d else None
            dias = '' if dd is None or dd < 0 else (' (hoje)' if dd == 0 else (' (amanha)' if dd == 1 else f' (em {dd} dias)'))
            lanca = f"{se_txt(c['prox_t'], c['prox_e'])} em {data_br(c['prox_data'])}{dias}"
        elif encerrada:
            lanca = 'serie encerrada'
        if status != 'acompanhando':
            tag = 'inativa'
        elif novo:
            alerta, tag = novo, 'novo'
        elif not a_ver and k in streaming:
            alerta = 'Em dia (streaming)'
        elif not a_ver:
            if encerrada:
                alerta = 'Encerrada: nada mais a assistir'
            else:
                alerta, tag = 'SEM EPISODIO NA FILA', 'vazio'
        elif faltando:
            alerta = 'faltam episodios (veja a aba Qualidade)'
        if status == 'finalizada':                            # encerrada por voce, mesmo que o TMDB nao marque
            categoria = CAT_ENCERRADAS
        elif status != 'acompanhando':
            categoria = CAT_PAUSADAS
        elif novo or a_ver:
            categoria = CAT_ASSISTIR                          # episodio novo que saiu (streaming ou a baixar) ou ja pronto na pasta
        elif encerrada:
            categoria = CAT_ENCERRADAS
        else:
            categoria = CAT_EM_DIA
        na_fila, proximo = len(lst), prox
        if k in streaming and not prox and status == 'acompanhando':      # streaming nao tem arquivo: usa o calendario
            cont = (contagens or {}).get(k) or {}
            ps, texto, disp = proximo_streaming(vt, c, cont, hoje)
            if disp:
                na_fila = fila_streaming(ps, c, cont)
            if disp or 'encerrada' not in texto:
                proximo = {'temporada': ps[0], 'episodio': ps[1]}
        linhas.append({'chave': k, 'serie': nome, 'grupo': grupo, 'status': status, 'nota': meta.get('nota'),
                       'obs': meta.get('obs') or '', 'na_fila': na_fila, 'visto': v, 'proximo': proximo,
                       'faltando': faltando, 'lanca': lanca, 'alerta': alerta, 'tag': tag, 'categoria': categoria})
    rank = {'novo': 0, 'vazio': 1, '': 2, 'inativa': 3}
    return sorted(linhas, key=lambda r: (CATEGORIAS.index(r['categoria']), rank.get(r['tag'], 2), r['serie'].lower()))


def proximo_streaming(vt, c, contagem=None, hoje=None):
    """Proximo episodio a ver de uma serie de streaming. vt=(t,e) do ultimo visto ou None; c = linha do calendario;
    contagem = {temporada: n de episodios} (se conhecida). Devolve (proximo (t,e), texto, disponivel)."""
    hoje = hoje or date.today()
    contagem = contagem or {}
    if not vt:
        prox = (1, 1)
    elif contagem.get(vt[0]) and vt[1] + 1 > contagem[vt[0]]:
        prox = (vt[0] + 1, 1)
    else:
        prox = (vt[0], vt[1] + 1)
    if not c or c.get('ult_t') is None or c.get('ult_e') is None:
        return prox, 'sem dados: atualize o calendario (aba Series)', False
    aired = (c['ult_t'], c['ult_e'])
    if prox <= aired:
        extra = ' (confira a temporada)' if vt and vt[0] < aired[0] and not contagem.get(vt[0]) else ''
        return prox, 'DISPONIVEL para assistir' + extra, True
    if (c.get('prox_t'), c.get('prox_e')) == prox and c.get('prox_data'):
        d = _data(c['prox_data'])
        dd = (d - hoje).days if d else None
        quando = '' if dd is None or dd < 0 else (' (hoje)' if dd == 0 else (' (amanha)' if dd == 1 else f' (em {dd} dias)'))
        return prox, f"Em dia. Proximo em {data_br(c['prox_data'])}{quando}", False
    if (c.get('situacao') or '').lower() in ENCERRADA:
        return prox, 'Em dia (serie encerrada)', False
    return prox, 'Em dia. Sem data do proximo', False


def fila_streaming(prox, c, contagem):
    """Quantos episodios ja lancados faltam ver, de prox=(t,e) ate o ultimo do calendario."""
    t_ult, e_ult = c['ult_t'], c['ult_e']
    if prox[0] == t_ult:
        return max(e_ult - prox[1] + 1, 0)
    resto = max(contagem[prox[0]] - prox[1] + 1, 0) if contagem.get(prox[0]) else 1
    return resto + sum(contagem.get(t, 0) for t in range(prox[0] + 1, t_ult)) + e_ult


def proximos_por_serie(eps, ultimos):
    """{chave da serie: (temporada, episodio)} do proximo a assistir (para marcar o cartao em 'Para assistir')."""
    res = {}
    for e in sorted(eps, key=lambda x: (x['serie'].lower(), x['temporada'], x['episodio'])):
        if not e.get('tem_video') or e.get('baixando'):
            continue
        k = e['serie'].lower()
        v = ultimos.get(k)
        if k not in res and (v is None or (e['temporada'], e['episodio']) > (v['s'], v['e'])):
            res[k] = (e['temporada'], e['episodio'])
    return res


# ------------------------------------------------------------------ qualidade dos arquivos
def _tam(caminho):
    try:
        return os.path.getsize(caminho)
    except OSError:
        return 0


def duplicados(eps):
    """Episodios com mais de um VIDEO. Mantem o maior (empate: .mkv). Devolve
    [{serie, ep, manter, remover: [(caminho, tamanho)]}]."""
    pref = {'.mkv': 0, '.mp4': 1, '.avi': 2}
    saida = []
    for e in eps:
        vids = [a for a in e['arquivos'] if os.path.splitext(a)[1].lower() in VIDEOS]
        if len(vids) < 2 or e.get('baixando'):
            continue
        ordem = sorted(vids, key=lambda a: (-_tam(a), pref.get(os.path.splitext(a)[1].lower(), 9)))
        saida.append({'serie': e['serie'], 'ep': se_txt(e['temporada'], e['episodio']),
                      'manter': (ordem[0], _tam(ordem[0])), 'remover': [(a, _tam(a)) for a in ordem[1:]]})
    return saida


def qualidade_baixa(eps, minimo_mb=120):
    """Videos de qualidade baixa, so pelo NOME do arquivo (360p/480p/576p, DVDRip, CAM, HDCAM, Telesync) ou por serem
    muito pequenos (menos de `minimo_mb` MB, o que num episodio costuma ser 480p ou pior). Nao abre o video.
    [{serie, ep, arquivo, motivo, tamanho}]"""
    padrao = re.compile(r'(?<![0-9])(360p|480p|576p)(?![0-9])|[. _\-](dvdrip|camrip|hdcam|telesync|hdts|cam)(?=[. _\-]|$)', re.I)
    saida = []
    for e in eps:
        if not e.get('tem_video') or e.get('baixando'):
            continue
        for a in e['arquivos']:
            if os.path.splitext(a)[1].lower() not in VIDEOS:
                continue
            tam = _tam(a)
            m = padrao.search(os.path.splitext(os.path.basename(a))[0])
            motivo = m.group(0).strip(' ._-').upper() if m else (f'so {tamanho_humano(tam)}' if 0 < tam < minimo_mb * 1048576 else '')
            if motivo:
                saida.append({'serie': e['serie'], 'ep': se_txt(e['temporada'], e['episodio']), 'arquivo': a, 'motivo': motivo, 'tamanho': tam})
    return saida


def ja_vistos_no_disco(eps, ultimos):
    """Episodios que continuam na pasta mesmo estando no ou antes do ultimo visto (informado ou marcado).
    Ignora o 'estimado' (nao e certeza). [{serie, ep, arquivos, tamanho}]"""
    saida = []
    for e in eps:
        v = ultimos.get(e['serie'].lower())
        if not v or v['origem'] == 'estimado' or not e.get('tem_video') or e.get('baixando'):
            continue
        if (e['temporada'], e['episodio']) <= (v['s'], v['e']):
            saida.append({'serie': e['serie'], 'ep': se_txt(e['temporada'], e['episodio']), 'arquivos': list(e['arquivos']),
                          'tamanho': sum(_tam(a) for a in e['arquivos']), 'visto': se_txt(v['s'], v['e'])})
    return saida


def uso_disco(pasta, eps):
    """({serie: (episodios, bytes)}, bytes totais, (total, usado, livre) do disco da pasta das series)"""
    por, nomes = {}, {}             # chave em minusculas: "NCIS New York" e "Ncis New York" sao a mesma serie
    total = 0
    for e in eps:
        k = e['serie'].lower()
        n, b = por.get(k, (0, 0))
        tam = sum(_tam(a) for a in e['arquivos'])
        por[k] = (n + 1, b + tam)
        nomes.setdefault(k, {}).setdefault(e['serie'], 0)
        nomes[k][e['serie']] += 1
        total += tam
    # nome mostrado = a grafia mais usada (empate: a que vem primeiro em ordem alfabetica, ex.: "NCIS" antes de "Ncis")
    por = {sorted(nomes[k].items(), key=lambda kv: (-kv[1], kv[0]))[0][0]: v for k, v in por.items()}
    try:
        du = shutil.disk_usage(pasta)
        disco = (du.total, du.used, du.free)
    except OSError:
        disco = (0, 0, 0)
    return por, total, disco


# ------------------------------------------------------------------ estatisticas
def estatisticas(assistidos, hoje=None, meses=12):
    """assistidos = pdb.episodios_assistidos. Devolve dict: total, mes_atual, ultimos_30, series (Counter),
    por_mes [(AAAA-MM, qtd)] dos ultimos `meses` meses (em ordem), ultima_data."""
    hoje = hoje or date.today()
    por_mes, por_chave, nomes = Counter(), Counter(), {}
    n30, n_mes = 0, 0
    for serie, _t, _e, dt in assistidos:
        k = re.sub(r'[^a-z0-9]+', '', unicodedata.normalize('NFKD', serie or '').encode('ascii', 'ignore').decode().lower()) or serie.lower()
        por_chave[k] += 1                                     # "NCIS New York", "Ncis New York", "Chicago P.D." e "Chicago Pd" = mesma serie
        nomes[k] = min(nomes.get(k, serie), serie)
        d = _data(dt)
        if not d:
            continue
        por_mes[d.strftime('%Y-%m')] += 1
        if (hoje - d).days <= 30:
            n30 += 1
        if (d.year, d.month) == (hoje.year, hoje.month):
            n_mes += 1
    lista, ano, mes = [], hoje.year, hoje.month
    for _ in range(meses):
        lista.append(f'{ano:04d}-{mes:02d}')
        mes -= 1
        if mes == 0:
            ano, mes = ano - 1, 12
    lista.reverse()
    datas = [dt for _s, _t, _e, dt in assistidos if _data(dt)]
    por_serie = Counter({nomes[k]: n for k, n in por_chave.items()})
    return {'total': len(assistidos), 'mes_atual': n_mes, 'ultimos_30': n30, 'series': por_serie,
            'por_mes': [(m, por_mes.get(m, 0)) for m in lista], 'ultima': max(datas) if datas else ''}


# ------------------------------------------------------------------ lista de links (legendas.net) dos episodios
SITE_LEGENDAS = 'https://legendas.net'
TIPO_ASSISTIR, TIPO_ATRASADO, TIPO_FUTURO = 'Para assistir', 'Atrasado', 'Futuro'


def url_episodio(tmdb, temporada, episodio):
    """Pagina publica do episodio no legendas.net (mesmo padrao da aba Buscar legenda). '' se faltar o codigo TMDB."""
    if not tmdb:
        return ''
    return f'{SITE_LEGENDAS}/tv_episode?tv_id={tmdb}&season={temporada}&episode={episodio}'


def listar_links(eps, ultimos, cal, estado, jf_proximos=(), info=None, hoje=None):
    """Linhas {serie, t, e, tipo, data, url} dos episodios:
      Para assistir = ja esta na pasta (video pronto);
      Atrasado      = ja foi lancado (calendario TMDB) e nao esta na pasta nem foi visto: os que faltam no meio da pasta e os
                      que sairam depois do ultimo que voce tem/viu;
      Futuro        = ainda vai sair (proximo do TMDB e estreias que o Jellyfin conhece).
    Series pausadas/abandonadas/finalizadas (aba Series) ficam so com o que ja esta na pasta.
    Sem rede: usa o que o banco ja tem (calendario, codigo TMDB, copia do Jellyfin)."""
    hoje = hoje or date.today()
    info = info or {}
    por_serie, nomes = {}, {}
    for e in eps:
        if e.get('tem_video') and not e.get('baixando'):
            k = e['serie'].lower()
            por_serie.setdefault(k, []).append(e)
            nomes[k] = e['serie']
    for k, v in (ultimos or {}).items():
        nomes.setdefault(k, v.get('nome') or k)

    def tmdb(k):
        return (estado.get(k) or {}).get('tmdb') or (cal.get(k) or {}).get('tmdb')

    def linha(k, t, e, tipo, data=''):
        return {'serie': nomes[k], 't': t, 'e': e, 'tipo': tipo, 'data': data, 'url': url_episodio(tmdb(k), t, e)}
    saida, vistos = [], set()

    def add(k, t, e, tipo, data=''):
        if (k, t, e) not in vistos:
            vistos.add((k, t, e))
            saida.append(linha(k, t, e, tipo, data))
    for k, lst in por_serie.items():
        for e in sorted(lst, key=lambda x: (x['temporada'], x['episodio'])):
            add(k, e['temporada'], e['episodio'], TIPO_ASSISTIR)
    for k in sorted(nomes):
        if (info.get(k) or {}).get('status', 'acompanhando') != 'acompanhando':
            continue
        v = ultimos.get(k) if ultimos else None
        vt = (v['s'], v['e']) if v else None
        lst = por_serie.get(k, [])
        for t, n in faltantes(lst, vt) if lst else []:
            add(k, t, n, TIPO_ATRASADO)
        conhecido = max([(e['temporada'], e['episodio']) for e in lst] + ([vt] if vt else []), default=None)
        lim = ultimo_lancado(cal.get(k), hoje)
        if lim and conhecido and lim > conhecido:
            ini_t, ini_e = (conhecido[0], conhecido[1] + 1) if lim[0] == conhecido[0] else (lim[0], 1)
            for n in range(ini_e, lim[1] + 1):
                add(k, ini_t, n, TIPO_ATRASADO)
        c = cal.get(k) or {}
        if c.get('prox_t') is not None and c.get('prox_e') is not None:
            d = _data(c.get('prox_data'))
            if not d or d > hoje:
                add(k, c['prox_t'], c['prox_e'], TIPO_FUTURO, d.strftime('%d/%m/%Y') if d else '')
    for p in jf_proximos or ():
        k = p['serie'].lower()
        d = _data(p.get('estreia'))
        if k in nomes and (not d or d > hoje) and (info.get(k) or {}).get('status', 'acompanhando') == 'acompanhando':
            add(k, p['temporada'], p['episodio'], TIPO_FUTURO, d.strftime('%d/%m/%Y') if d else '')
    ordem = {TIPO_ATRASADO: 0, TIPO_ASSISTIR: 1, TIPO_FUTURO: 2}
    return sorted(saida, key=lambda r: (r['serie'].lower(), r['t'], r['e'], ordem[r['tipo']]))


def texto_links(linhas, so_url=False):
    """Uma linha por episodio: 'Serie S05E06 (Atrasado) - URL' (ou so a URL)."""
    if so_url:
        return '\n'.join(r['url'] for r in linhas if r['url'])
    return '\n'.join(f"{r['serie']} {se_txt(r['t'], r['e'])} ({r['tipo']}{' - ' + r['data'] if r['data'] else ''}) - "
                     f"{r['url'] or 'sem codigo TMDB'}" for r in linhas)


# ------------------------------------------------------------------ legendas automaticas
def candidatos_legenda(eps, ignoradas, tentativas, retry_horas, agora=None):
    """Episodios com video pronto e SEM legenda, de series acompanhadas, que nao foram tentados ha menos de retry_horas.
    Cada item traz 'video' (caminho)."""
    agora = agora or datetime.now()
    saida = []
    for e in eps:
        if e['serie'].lower() in ignoradas or not e.get('tem_video') or e.get('baixando'):
            continue
        exts = [os.path.splitext(a)[1].lower() for a in e['arquivos']]
        if any(x in LEGENDAS for x in exts):
            continue
        video = next((a for a in e['arquivos'] if os.path.splitext(a)[1].lower() in VIDEOS), None)
        if not video:
            continue
        t = tentativas.get(f"{e['serie'].lower()}|{e['temporada']}|{e['episodio']}")
        if t and t.get('ultima'):
            try:
                if agora - datetime.strptime(t['ultima'], '%Y-%m-%dT%H:%M:%S') < timedelta(hours=retry_horas):
                    continue
            except ValueError:
                pass
        saida.append(dict(e, video=video))
    return sorted(saida, key=lambda x: (x['serie'].lower(), x['temporada'], x['episodio']))


def release_de(item):
    """Nome da release da legenda (Legendas.net ou SubDL), sem extensao."""
    bruto = item.get('release_name') or urllib.parse.unquote(urllib.parse.urlsplit(item.get('path') or item.get('url') or '').path.rsplit('/', 1)[-1])
    return re.sub(r'\.(srt|zip|rar)$', '', bruto or '', flags=re.I).strip()


def baixar_legendas_auto(banco, cli, candidatos, estado, maximo=10, parar=None, subdl=None, resumo=None):
    """Procura e baixa (ao lado do video) a legenda de cada candidato, ate `maximo` episodios.
    Primeiro no Legendas.net (`cli` = legendas_serie.Cliente; pode ser None) e, se nao achar, no SubDL (`subdl` = subdl_cfg).
    `resumo` (dict opcional) recebe 'fontes' (quantas de cada site) e 'avisos' (textos). Devolve (baixadas, novos_estados)."""
    baixadas, novos = [], {}
    resumo = resumo if resumo is not None else {}
    resumo.setdefault('fontes', {})
    resumo.setdefault('avisos', [])
    ln_ativo = cli is not None
    for e in candidatos[:maximo]:
        if parar and parar():
            break
        k = e['serie'].lower()
        est = estado.setdefault(k, {})
        destino = e.get('destino') or (os.path.splitext(e['video'])[0] + '.srt')   # sem video: 'destino' = pasta da serie
        fonte, erro, tid, release = None, None, est.get('tmdb'), ''
        if ln_ativo:
            try:
                tid = tid or cli.achar_serie(e['serie'])
                if tid:
                    if est.get('tmdb') != tid:
                        est['tmdb'] = tid
                        novos[k] = est
                    itens = cli.legendas_do_episodio(tid, e['temporada'], e['episodio'])
                    if itens:
                        cli.baixar_srt(itens[0], destino)
                        fonte, release = 'Legendas.net', release_de(itens[0])
            except Exception as ex:                    # login recusado, sem rede, cota...: segue para o SubDL
                erro = f'Legendas.net: {ex}'
                if '/login' in str(ex) or 'sem conexao' in str(ex):
                    ln_ativo = False                   # nao adianta insistir nesta rodada
                    resumo['avisos'].append(erro)
        if not fonte and subdl:
            try:
                itens = subdl_procurar(subdl, e['serie'], tid, e['temporada'], e['episodio'])
                if itens:
                    subdl_baixar(subdl, itens[0], destino, (e['temporada'], e['episodio']))
                    fonte, release = 'SubDL', release_de(itens[0])
            except (ErroExterno, zipfile.BadZipFile) as ex:
                erro = f'SubDL: {ex}'
                if erro not in resumo['avisos']:
                    resumo['avisos'].append(erro)
        if fonte:
            resumo['fontes'][fonte] = resumo['fontes'].get(fonte, 0) + 1
            resumo.setdefault('releases', []).append((e['serie'], se_txt(e['temporada'], e['episodio']), fonte, release))
            pdb.gravar_legenda_auto(banco, e['serie'], e['temporada'], e['episodio'], f'baixada ({fonte}): {release}')
            baixadas.append(destino)
        else:
            pdb.gravar_legenda_auto(banco, e['serie'], e['temporada'], e['episodio'], erro or 'ainda nao saiu')
    return baixadas, novos
