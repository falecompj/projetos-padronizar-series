"""Trakt (trakt.tv): envia para a sua conta o que voce marcou como assistido (SEM tkinter, so biblioteca padrao).
Serve de backup do historico e deixa ver no celular. So ENVIA o historico; nao le nem apaga nada do Trakt.

No .env (nada fixo no codigo):
  TRAKT_CLIENT_ID, TRAKT_CLIENT_SECRET   crie um app gratis em trakt.tv/oauth/applications/new
                                         (Redirect uri: urn:ietf:wg:oauth:2.0:oob)
O login (tokens) fica no arquivo trakt_token.json dentro de _Organizador (fora do banco e do "Exportar dados").
Para entrar: aba Manutencao > Avisos > "Conectar ao Trakt" (mostra um codigo para digitar em trakt.tv/activate).
"""
import json
import os
import time
from datetime import datetime, timezone

import padronizar_db as pdb
import padronizar_extras as ext

ErroExterno = ext.ErroExterno
API = 'https://api.trakt.tv'


def trakt_cfg(envs):
    cid, sec = ext.pega_env(envs, 'TRAKT_CLIENT_ID'), ext.pega_env(envs, 'TRAKT_CLIENT_SECRET')
    return {'id': cid, 'segredo': sec} if cid and sec else None


def _req(cfg, caminho, corpo, token=None):
    hdr = {'Content-Type': 'application/json', 'trakt-api-version': '2', 'trakt-api-key': cfg['id']}
    if token:
        hdr['Authorization'] = 'Bearer ' + token
    return ext._http_json(API + caminho, hdr, 'POST', json.dumps(corpo).encode('utf-8'), timeout=30)


# ---- login por codigo (device flow): voce digita o codigo no site, sem colar senha aqui
def iniciar_dispositivo(cfg):
    """{'user_code', 'verification_url', 'device_code', 'expires_in', 'interval'}"""
    return _req(cfg, '/oauth/device/code', {'client_id': cfg['id']})


def aguardar_dispositivo(cfg, dados, parar=None, dormir=time.sleep):
    """Espera voce autorizar no site e devolve os tokens. Levanta ErroExterno se expirar, for negado ou `parar()` for verdadeiro."""
    fim = time.time() + int(dados.get('expires_in', 600))
    intervalo = max(1, int(dados.get('interval', 5)))
    while time.time() < fim:
        if parar and parar():
            raise ErroExterno('login cancelado')
        try:
            r = _req(cfg, '/oauth/device/token', {'code': dados['device_code'], 'client_id': cfg['id'], 'client_secret': cfg['segredo']})
            if r and r.get('access_token'):
                return r
        except ErroExterno as e:
            t = str(e)
            if 'HTTP 400' in t or 'HTTP 429' in t:           # 400 = ainda nao autorizou; 429 = devagar
                dormir(intervalo + (2 if 'HTTP 429' in t else 0))
                continue
            if 'HTTP 418' in t:
                raise ErroExterno('voce negou o acesso no Trakt')
            if 'HTTP 410' in t or 'HTTP 404' in t or 'HTTP 409' in t:
                raise ErroExterno('o codigo expirou ou ja foi usado: tente conectar de novo')
            raise
        dormir(intervalo)
    raise ErroExterno('o codigo expirou: tente conectar de novo')


# ---- tokens em arquivo (fora do banco)
def caminho_token(pasta_cfg):
    return os.path.join(pasta_cfg, 'trakt_token.json')


def ler_tokens(caminho):
    try:
        with open(caminho, encoding='utf-8') as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


def gravar_tokens(caminho, t):
    os.makedirs(os.path.dirname(os.path.abspath(caminho)), exist_ok=True)
    with open(caminho, 'w', encoding='utf-8') as f:
        json.dump({k: t.get(k) for k in ('access_token', 'refresh_token', 'expires_in', 'created_at')}, f)


def token_valido(cfg, caminho, agora=None):
    """Access token em uso; renova sozinho se faltar menos de 7 dias para vencer. None se nao esta conectado."""
    t = ler_tokens(caminho)
    if not t or not t.get('access_token'):
        return None
    agora = agora or time.time()
    vence = (t.get('created_at') or 0) + (t.get('expires_in') or 0)
    if vence - agora < 7 * 86400 and t.get('refresh_token'):
        novo = _req(cfg, '/oauth/token', {'refresh_token': t['refresh_token'], 'client_id': cfg['id'], 'client_secret': cfg['segredo'],
                                          'redirect_uri': 'urn:ietf:wg:oauth:2.0:oob', 'grant_type': 'refresh_token'})
        if novo and novo.get('access_token'):
            gravar_tokens(caminho, novo)
            t = novo
    return t['access_token']


# ---- o que enviar
def _utc(iso_local):
    """'2026-12-10T21:15:00' (hora deste PC) -> '2026-12-11T00:15:00.000Z'."""
    try:
        d = datetime.strptime((iso_local or '')[:19], '%Y-%m-%dT%H:%M:%S').astimezone(timezone.utc)
    except ValueError:
        d = datetime.now(timezone.utc)
    return d.strftime('%Y-%m-%dT%H:%M:%S.000Z')


def chave_ep(serie, t, e):
    return f'{serie.lower()}|{int(t)}|{int(e)}'


def pendentes(banco, estado, cal):
    """(itens a enviar, nomes de series SEM codigo TMDB). Item = {tmdb, serie, t, e, quando}."""
    ja = pdb.trakt_enviados(banco)
    itens, sem_id = [], set()
    for serie, t, e, dt in pdb.episodios_assistidos(banco):
        if chave_ep(serie, t, e) in ja:
            continue
        tid = ext.tmdb_id_da_serie(serie, estado, cal)
        if not tid:
            sem_id.add(serie)
            continue
        itens.append({'tmdb': int(tid), 'serie': serie, 't': int(t), 'e': int(e), 'quando': _utc(dt)})
    return itens, sorted(sem_id)


def _corpo(itens):
    shows = {}
    for i in itens:
        temp = shows.setdefault(i['tmdb'], {}).setdefault(i['t'], [])
        temp.append({'number': i['e'], 'watched_at': i['quando']})
    return {'shows': [{'ids': {'tmdb': tid}, 'seasons': [{'number': n, 'episodes': eps} for n, eps in sorted(temps.items())]}
                      for tid, temps in shows.items()]}


def enviar(cfg, token, itens):
    """Manda `itens` ao Trakt. Devolve (chaves enviadas, nomes de series que o Trakt nao encontrou)."""
    r = _req(cfg, '/sync/history', _corpo(itens), token) or {}
    perdidos = {s.get('ids', {}).get('tmdb') for s in (r.get('not_found') or {}).get('shows') or []}
    ok = [chave_ep(i['serie'], i['t'], i['e']) for i in itens if i['tmdb'] not in perdidos]
    return ok, sorted({i['serie'] for i in itens if i['tmdb'] in perdidos})


def enviar_pendentes(banco, cfg, pasta_cfg, estado, cal, lote=400):
    """Envia ao Trakt tudo que ainda nao foi (guarda o que foi, para nao duplicar). Devolve texto de situacao."""
    token = token_valido(cfg, caminho_token(pasta_cfg))
    if not token:
        return 'Trakt: nao conectado (aba Avisos > Conectar ao Trakt).'
    itens, sem_id = pendentes(banco, estado, cal)
    enviados, perdidos = 0, set()
    for i in range(0, len(itens), lote):
        ok, nao = enviar(cfg, token, itens[i:i + lote])
        pdb.marcar_trakt(banco, ok)
        enviados += len(ok)
        perdidos.update(nao)
    txt = f'Trakt: {enviados} episodio(s) enviado(s).' if itens else 'Trakt: nada novo para enviar.'
    if sem_id:
        txt += ' Sem codigo TMDB (atualize o calendario na aba Series): ' + ', '.join(sem_id[:5]) + ('...' if len(sem_id) > 5 else '') + '.'
    if perdidos:
        txt += ' O Trakt nao achou: ' + ', '.join(sorted(perdidos)[:5]) + '.'
    return txt
