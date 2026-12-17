"""Bot do Telegram como controle de series (sem videos): voce manda comandos e ele responde / marca episodios.

Quem atende: a janela do programa (enquanto aberta) OU o agente (`--agente --loop`), nunca os dois ao mesmo tempo.
Seguranca: so o(s) chat(s) de TELEGRAM_CHAT_ID sao atendidos; mensagens de qualquer outro chat sao ignoradas.
Desligar: TELEGRAM_COMANDOS=nao no .env.
Resposta rapida: `espera` = espera longa no Telegram (a mensagem chega na hora, sem esperar o proximo ciclo) e a leitura das pastas fica em
cache (BIB_TTL). O modo mais rapido e o processo proprio `--bot` (bot.ps1), que nao depende da janela nem das rodadas do agente.

Comandos (ver AJUDA): /assistir /serie /visto /ate /temporada /desfazer /semana /stats /add /ajuda
Marcar um episodio = ter visto tudo ate ele (mesma regra da tela "Marcar visto (streaming)"); as marcacoes entram nas estatisticas
com o arquivo '(streaming)'. Nao mexe em videos.
"""
import hashlib
import json
import os
import re
import threading
import time
import traceback
from datetime import date, datetime

import padronizar_avisos as av
import padronizar_db as pdb
import padronizar_extras as ext

VERSAO = '2026.12.17-rapido'
_AVISOU = False

AJUDA = (
    'Controle de series - comandos:\n'
    '/menu - menu com botoes (tambem: mande so o nome da serie para procurar)\n/assistir - o que ha para assistir agora\n'
    '/serie nome - ficha da serie (ultimo visto, proximo, lancamento, onde assistir)\n'
    '/visto nome - marca o proximo episodio como visto\n'
    '/visto nome S02E05 - marca ate esse episodio (igual a /ate)\n'
    '/ate nome S02E05 - marca tudo ate esse episodio (se for anterior, volta a marcacao)\n'
    '/temporada nome 2 - marca a temporada inteira (os lancados)\n'
    '/desfazer - desfaz a ultima marcacao feita por aqui\n'
    '/semana - lancamentos dos proximos 7 dias\n'
    '/stats - estatisticas do mes\n'
    '/add nome ou /add id|link do TMDB [esposa] [streaming] [visto] - inclui a serie\n'
    '   esposa = grupo "Eu e Esposa"; streaming = serie de streaming; visto = ja assisti tudo ate o ultimo lancado\n'
    '/ajuda - esta lista')

MENU = [('menu', 'Menu com botoes'), ('buscar', 'Procurar uma serie'), ('assistir', 'O que ha para assistir agora'), ('serie', 'Ficha de uma serie'), ('visto', 'Marcar proximo episodio visto'),
        ('ate', 'Marcar ate um episodio'), ('temporada', 'Marcar temporada inteira'), ('desfazer', 'Desfazer ultima marcacao'),
        ('semana', 'Lancamentos da semana'), ('stats', 'Estatisticas do mes'), ('add', 'Adicionar serie'), ('ajuda', 'Lista de comandos')]

COMANDOS_QUE_GRAVAM = {'visto', 'ate', 'temporada', 'desfazer', 'add'}
IDADE_MAX_GRAVAR = 6 * 3600           # mensagem de marcar mais velha que isso e ignorada (PC desligado/dormindo)
IDADE_MAX_LER = 24 * 3600


# ---------------------------------------------------------------- utilitarios
def _lista(cfg, chave):
    return {x.strip().lower() for x in (cfg.get(chave) or '').split('|') if x.strip()}


def _pos(v):
    return (v['s'], v['e']) if v else (0, 0)


def _se(p):
    return ext.se_txt(*p)


# A leitura das pastas (os.walk + stat de cada episodio) e a parte lenta de cada comando: fica em cache.
BIB_TTL = 90                    # segundos; o processo --bot aumenta e renova em segundo plano
_BIB = {'t': 0.0, 'pasta': None, 'eps': None}
_BIB_LOCK = threading.Lock()


def biblioteca(L, pasta, forcar=False):
    """Episodios das pastas (L.listar_biblioteca) com cache de BIB_TTL segundos. Devolve uma copia rasa (cada comando pode mexer a vontade)."""
    with _BIB_LOCK:
        if not forcar and _BIB['eps'] is not None and _BIB['pasta'] == pasta and time.time() - _BIB['t'] < BIB_TTL:
            return [dict(e) for e in _BIB['eps']]
    eps = L.listar_biblioteca(pasta)                                  # fora do lock: um comando nao espera o outro
    with _BIB_LOCK:
        _BIB.update(t=time.time(), pasta=pasta, eps=eps)
    return [dict(e) for e in eps]


class Ctx:
    """Fotografia dos dados no momento do comando (igual a que as abas Series/Streaming usam)."""

    def __init__(self, L, pasta, envs):
        self.L, self.pasta, self.envs = L, pasta, envs
        self.db = L.banco(pasta)
        eps = biblioteca(L, pasta)
        self.series = L.todas_series(pasta, eps)
        self.cfg = pdb.ler_dict(self.db, 'config')
        self.cal = pdb.ler_calendario(self.db)
        self.stream = pdb.ler_streaming(self.db)
        self.streams = _lista(self.cfg, 'series_streaming')
        self.rows = ext.montar_painel(self.series, eps, pdb.ler_series_info(self.db), self.cal, L.ler_ultimos_vistos(pasta, eps),
                                      ativas=_lista(self.cfg, 'series_ativas'), streaming=self.streams)
        self.por_chave = {r['chave']: r for r in self.rows}
        self.chave_tmdb = ext.tmdb_chave(envs)
        self.markup = None                    # botoes da resposta (None = so o botao Menu)

    def contagem(self, k):
        try:
            return {int(a): int(b) for a, b in json.loads(self.cfg.get('temporadas_' + k) or '{}').items()}
        except (ValueError, TypeError, AttributeError):
            return {}

    def proximo(self, r):
        """(proximo (t,e) ou None, texto, disponivel agora) - streaming usa o calendario; as demais, o que esta pronto na pasta."""
        k = r['chave']
        vt = _pos(r['visto']) if r['visto'] else None
        if k in self.streams:
            return ext.proximo_streaming(vt, self.cal.get(k), self.contagem(k))
        p = r['proximo']
        return ((p['temporada'], p['episodio']), '', True) if p else (None, '', False)

    def onde(self, k, n=4):
        return ext.provedores_curtos((self.stream.get(k) or {}).get('provedores') or '', n)


def _id(k):
    """Identificador curto da serie para o callback_data dos botoes (limite de 64 bytes)."""
    return hashlib.md5(k.encode('utf-8')).hexdigest()[:8]


def _mk(*linhas):
    """Teclado de botoes sob a mensagem. Cada linha = lista de (texto, 'callback_data' ou {'url': ...})."""
    return {'inline_keyboard': [[({'text': t, 'url': d['url']} if isinstance(d, dict) else {'text': t, 'callback_data': d}) for t, d in ln]
                                for ln in linhas if ln]}


MENU_RODAPE = [('\u2b05 Menu', 'm:m')]       # botao 'voltar ao menu' (em todas as telas)
MENU_INLINE = _mk([('Assistir agora', 'm:a'), ('Lancamentos da semana', 'm:s')],
                  [('Estatisticas', 'm:t'), ('Desfazer ultima marcacao', 'm:d')],
                  [('Buscar serie', 'm:b'), ('Adicionar serie', 'm:n')])
SEM_TECLADO = {'remove_keyboard': True}      # tira o teclado fixo (Assistir/Semana/...) que versoes anteriores colocavam no chat


def achar(nome, series):
    """Chaves das series cujo nome combina com o digitado: igual > comeca com > contem."""
    alvo = ext.norm(nome)
    if not alvo:
        return []
    for teste in (lambda n: n == alvo, lambda n: n.startswith(alvo), lambda n: alvo in n):
        achados = [k for k, (n, _g) in series.items() if teste(ext.norm(n))]
        if achados:
            return sorted(achados, key=lambda k: series[k][0].lower())
    return []


def _escolher(ctx, nome):
    """(linha, None) ou (None, mensagem de erro/ambiguidade)."""
    if not nome.strip():
        return None, 'Diga o nome da serie. Ex.: /visto Outlander'
    ks = achar(nome, ctx.series)
    if not ks:
        return None, f'Nao achei "{nome.strip()}" no controle.'
    if len(ks) > 1:
        ctx.markup = _mk(*[[(ctx.series[k][0], 'f:' + _id(k))] for k in ks[:12]], MENU_RODAPE)
        return None, 'Mais de uma serie combina, toque na que quer:'
    return ctx.por_chave.get(ks[0]), None


RE_EP = re.compile(r'\b[sS](\d{1,2})\s*[eE](\d{1,3})\b|\b(\d{1,2})[xX](\d{1,3})\b')


def _separar_ep(args):
    """('nome', (t, e) ou None) a partir de 'Outlander S02E05'."""
    m = RE_EP.search(args)
    if not m:
        return args.strip(), None
    t, e = (m.group(1), m.group(2)) if m.group(1) else (m.group(3), m.group(4))
    return (args[:m.start()] + ' ' + args[m.end():]).strip(), (int(t), int(e))


# ---------------------------------------------------------------- marcar visto
def _temporadas(ctx, r):
    """Temporadas do TMDB [{'t','eps':[(e, data)]}] ou [] (sem chave/rede). Guarda a contagem por temporada na config."""
    if not ctx.chave_tmdb:
        return []
    try:
        tid = ext.tmdb_id_da_serie(r['serie'], pdb.ler_estado(ctx.db), ctx.cal, ctx.chave_tmdb)
        temporadas = ext.tmdb_temporadas(tid, ctx.chave_tmdb) if tid else []
    except Exception:
        return []
    if temporadas:
        try:
            pdb.gravar_config(ctx.db, 'temporadas_' + r['chave'], json.dumps({str(t['t']): len(t['eps']) for t in temporadas}))
        except (OSError, ValueError):
            pass
    return temporadas


def _lancados(temporadas, hoje):
    return {t['t']: [e for e, d in t['eps'] if d and d <= hoje] for t in temporadas}


def _eps_entre(antigo, novo, temporadas, hoje):
    """Episodios (lancados) depois de `antigo` ate `novo`, para as estatisticas."""
    if temporadas:
        alvo = [(t['t'], e) for t in temporadas for e, d in t['eps'] if d and d <= hoje and antigo < (t['t'], e) <= novo]
        if alvo:
            return alvo
    elif antigo[0] == novo[0] and novo[1] > antigo[1] and novo[1] - antigo[1] <= 80:
        return [(novo[0], e) for e in range(antigo[1] + 1, novo[1] + 1)]
    return [novo]


def gravar_posicao(ctx, r, novo, temporadas=()):
    """Grava a nova posicao (ultimo visto) de uma serie, ajusta as estatisticas ('(streaming)') e guarda o que precisa p/ /desfazer."""
    db, nome = ctx.db, r['serie']
    antigo = _pos(r['visto'])
    hoje = date.today().strftime('%Y-%m-%d')
    pdb.backup_tabela(db, 'ultimos_vistos')
    if novo == (0, 0):
        pdb.salvar_linha(db, 'ultimos_vistos', nome, 'S00E00', 0, None)
    else:
        pdb.salvar_linha(db, 'ultimos_vistos', nome, _se(novo), 1, None)
    novos, removidos = [], []
    with pdb.conexao(db) as c:
        if novo < antigo:                                   # voltou: tira das estatisticas o que estava marcado alem da nova posicao
            for row in c.execute("SELECT id, temporada, episodio, data FROM assistidas WHERE lower(serie)=? AND arquivo='(streaming)' "
                                 "AND (temporada > ? OR (temporada = ? AND episodio > ?))", (nome.lower(), novo[0], novo[0], novo[1])).fetchall():
                removidos.append([row['temporada'], row['episodio'], row['data']])
            c.execute("DELETE FROM assistidas WHERE lower(serie)=? AND arquivo='(streaming)' "
                      "AND (temporada > ? OR (temporada = ? AND episodio > ?))", (nome.lower(), novo[0], novo[0], novo[1]))
        ja = {(a, b) for a, b in c.execute('SELECT temporada, episodio FROM assistidas WHERE lower(serie)=?', (nome.lower(),))}
    if novo > antigo:
        for a, b in _eps_entre(antigo, novo, temporadas, hoje):
            if (a, b) not in ja:
                pdb.registrar_assistidas(db, nome, a, b, [('(streaming)', '(streaming)')])
                novos.append([a, b])
    pdb.meta_gravar(db, 'bot_desfazer', json.dumps({'serie': nome, 'antigo': list(antigo), 'novos': novos, 'removidos': removidos}))
    return antigo, len(novos), len(removidos)


def cmd_marcar(ctx, args, modo):
    """modo: 'visto' (sem episodio = o proximo), 'ate' (precisa do episodio)."""
    nome, ep = _separar_ep(args)
    r, erro = _escolher(ctx, nome)
    if erro:
        return erro, False
    hoje = date.today().strftime('%Y-%m-%d')
    antigo = _pos(r['visto'])
    temporadas = []
    if ep is None:
        if modo == 'ate':
            return 'Informe o episodio. Ex.: /ate Outlander S02E05', False
        prox, texto, disp = ctx.proximo(r)
        if not prox or not disp:
            return f"{r['serie']}: nada novo para marcar. {texto}".strip(), False
        novo = prox
    else:
        novo = ep
        temporadas = _temporadas(ctx, r)
        if temporadas and novo > antigo and novo[1] not in _lancados(temporadas, hoje).get(novo[0], []):
            return f"{r['serie']}: {_se(novo)} ainda nao foi lancado (ou nao existe).", False
    if novo == antigo:
        return f"{r['serie']}: ja estava em {_se(novo)}.", False
    antigo, qtd, tirados = gravar_posicao(ctx, r, novo, temporadas)
    ctx.markup = _mk([('Desfazer', 'm:d'), ('Ficha', 'f:' + _id(r['chave']))], [('Voltar a lista', 'm:a')] + MENU_RODAPE)
    de = _se(antigo) if antigo != (0, 0) else 'nada visto'
    if novo < antigo:
        return f"{r['serie']}: voltei de {de} para {_se(novo)} ({tirados} marcacao(oes) saiu(ram) das estatisticas). /desfazer desfaz.", True
    return f"{r['serie']}: marcada ate {_se(novo)} (antes: {de}; {qtd} episodio(s) nas estatisticas). /desfazer desfaz.", True


def cmd_temporada(ctx, args):
    m = re.search(r'(\d{1,2})\s*$', args.strip())
    if not m:
        return 'Use: /temporada nome numero. Ex.: /temporada Outlander 2', False
    n = int(m.group(1))
    r, erro = _escolher(ctx, args[:m.start()])
    if erro:
        return erro, False
    temporadas = _temporadas(ctx, r)
    if not temporadas:
        return 'Preciso do TMDB (TMDB_API_KEY no .env e internet) para saber os episodios da temporada.', False
    lanc = _lancados(temporadas, date.today().strftime('%Y-%m-%d')).get(n, [])
    if not lanc:
        return f"{r['serie']}: a temporada {n} nao tem episodio lancado.", False
    novo = (n, max(lanc))
    antigo = _pos(r['visto'])
    if novo == antigo:
        return f"{r['serie']}: ja estava em {_se(novo)}.", False
    antigo, qtd, tirados = gravar_posicao(ctx, r, novo, temporadas)
    return (f"{r['serie']}: temporada {n} marcada (agora em {_se(novo)}; {qtd} episodio(s) nas estatisticas"
            + (f', {tirados} saiu(ram) das estatisticas' if tirados else '') + '). /desfazer desfaz.'), True


def cmd_desfazer(ctx):
    try:
        u = json.loads(pdb.meta_ler(ctx.db, 'bot_desfazer') or '')
    except ValueError:
        u = None
    if not u:
        return 'Nada para desfazer.', False
    nome, antigo = u['serie'], tuple(u['antigo'])
    pdb.backup_tabela(ctx.db, 'ultimos_vistos')
    if antigo == (0, 0):
        pdb.salvar_linha(ctx.db, 'ultimos_vistos', nome, 'S00E00', 0, None)
    else:
        pdb.salvar_linha(ctx.db, 'ultimos_vistos', nome, _se(antigo), 1, None)
    with pdb.conexao(ctx.db) as c:
        for t, e in u.get('novos') or []:
            c.execute("DELETE FROM assistidas WHERE lower(serie)=? AND temporada=? AND episodio=? AND arquivo='(streaming)'", (nome.lower(), t, e))
    for t, e, data in u.get('removidos') or []:
        pdb.registrar_assistidas(ctx.db, nome, t, e, [('(streaming)', '(streaming)')], data=data)
    pdb.meta_gravar(ctx.db, 'bot_desfazer', '')
    return f"{nome}: voltou para {_se(antigo) if antigo != (0, 0) else 'nada visto'}.", True


# ---------------------------------------------------------------- consultas
def cmd_assistir(ctx):
    stream, arquivo, novos, botoes = [], [], [], []
    for r in ctx.rows:
        if r['status'] != 'acompanhando' or r['categoria'] != ext.CAT_ASSISTIR:
            continue
        prox, texto, disp = ctx.proximo(r)
        onde = ctx.onde(r['chave'], 3)
        if r['chave'] in ctx.streams:
            if disp and prox:
                stream.append(f"- {r['serie']} {_se(prox)}" + (f' ({onde})' if onde else ''))
                botoes.append((f"{r['serie']} {_se(prox)}", r['chave']))
        elif prox:
            arquivo.append(f"- {r['serie']} {_se(prox)}" + (f" ({r['na_fila']} na fila)" if r['na_fila'] > 1 else ''))
            botoes.append((f"{r['serie']} {_se(prox)}", r['chave']))
        elif r['tag'] == 'novo':
            novos.append(f"- {r['serie']}: {r['alerta'].replace('EP NOVO: ', '')}")
            botoes.append((r['serie'], r['chave']))
    partes = []
    if stream:
        partes.append(f'STREAMING ({len(stream)}):\n' + '\n'.join(stream))
    if arquivo:
        partes.append(f'PRONTAS NA PASTA ({len(arquivo)}):\n' + '\n'.join(arquivo))
    if novos:
        partes.append(f'SAIU E NAO ESTA NA PASTA ({len(novos)}):\n' + '\n'.join(novos))
    if botoes:
        partes.append('Toque numa serie para marcar ou ver a ficha.')
    ctx.markup = _mk(*[[(t, 'f:' + _id(k))] for t, k in botoes[:40]], MENU_RODAPE)
    return ('\n\n'.join(partes) if partes else 'Nada para assistir agora.'), False


def cmd_serie(ctx, args):
    r, erro = _escolher(ctx, args)
    if erro:
        return erro, False
    k = r['chave']
    prox, texto, disp = ctx.proximo(r)
    linhas = [f"{r['serie']}", f"Grupo: {r['grupo']}  |  {r['status']}  |  {r['categoria'].split(' /')[0]}" +
              ('  |  streaming' if k in ctx.streams else ''),
              'Ultimo visto: ' + (_se(_pos(r['visto'])) if r['visto'] else '-')]
    if prox:
        linhas.append('Proximo a ver: ' + _se(prox) + ('' if disp else ' (ainda nao disponivel)'))
    elif texto:
        linhas.append(texto)
    if r['lanca']:
        linhas.append('Proximo lancamento: ' + r['lanca'])
    if r['alerta']:
        linhas.append(r['alerta'])
    onde = ctx.onde(k)
    if onde:
        linhas.append('Onde assistir: ' + onde)
    ctx.markup = _botoes_ficha(ctx, r, prox, disp)
    return '\n'.join(linhas), False


def _botoes_ficha(ctx, r, prox, disp):
    k = r['chave']
    linhas = []
    if prox and disp:
        linhas.append([(f'Marcar {_se(prox)} como visto', 'v:' + _id(k))])
    tid = ((pdb.ler_estado(ctx.db).get(k) or {}).get('tmdb')) or (ctx.cal.get(k) or {}).get('tmdb')
    if tid:
        linhas.append([('Abrir no TMDB', {'url': f'https://www.themoviedb.org/tv/{tid}?language=pt-BR'})])
    linhas.append([('Voltar a lista', 'm:a')] + MENU_RODAPE)
    return _mk(*linhas)


def cmd_busca(ctx, nome):
    """Texto livre = procurar a serie no controle (1 achado: ficha; varios: botoes)."""
    if not achar(nome, ctx.series):
        ctx.markup = _mk([('Procurar no TMDB e adicionar', 'p:' + nome[:40])], MENU_RODAPE)
        return f'Nao achei "{nome.strip()}" no controle.', False
    return cmd_serie(ctx, nome)


def cmd_semana(ctx, dias=7):
    hoje = date.today()
    itens = []
    for r in ctx.rows:
        if r['status'] != 'acompanhando':
            continue
        c = ctx.cal.get(r['chave']) or {}
        d = ext._data(c.get('prox_data')) if c.get('prox_data') else None
        if d and 0 <= (d - hoje).days <= dias and c.get('prox_t') is not None:
            itens.append((d, r['serie'], _se((c['prox_t'], c['prox_e'])), r['chave'] in ctx.streams))
    if not itens:
        return f'Nenhum lancamento conhecido nos proximos {dias} dias.', False
    itens.sort()
    return f'Lancamentos dos proximos {dias} dias:\n' + '\n'.join(
        f"{d:%d/%m} {['seg', 'ter', 'qua', 'qui', 'sex', 'sab', 'dom'][d.weekday()]}  {n} {se}" + ('  [streaming]' if s else '')
        for d, n, se, s in itens), False


def cmd_stats(ctx):
    st = ext.estatisticas(pdb.episodios_assistidos(ctx.db))
    linhas = [f"Este mes: {st['mes_atual']} episodio(s)  |  ultimos 30 dias: {st['ultimos_30']}  |  total: {st['total']}"]
    top = st['series'].most_common(5)
    if top:
        linhas.append('Mais vistas: ' + '; '.join(f'{n} ({q})' for n, q in top))
    meses = [f'{m[5:7]}/{m[:4]}: {q}' for m, q in st['por_mes'][-3:]]
    if meses:
        linhas.append('Ultimos meses: ' + '  |  '.join(meses))
    return '\n'.join(linhas), False


# ---------------------------------------------------------------- /add
def cmd_add(ctx, args):
    if not ctx.chave_tmdb:
        return 'Defina TMDB_API_KEY no .env para adicionar series.', False
    txt = args.strip()
    baixo = ' ' + txt.lower() + ' '
    stream = bool(re.search(r'\bstream(ing)?\b', baixo))
    visto = bool(re.search(r'\b(visto|assistida|tudo)\b', baixo))
    esposa = bool(re.search(r'\besposa\b', baixo))
    txt = re.sub(r'\b(stream(ing)?|visto|assistida|tudo|esposa|eu e)\b', ' ', txt, flags=re.I)
    txt = re.sub(r'\s+', ' ', txt).strip()
    if not txt:
        return 'Use: /add nome da serie  ou  /add 272418  (opcoes: esposa, streaming, visto)', False
    tid = ext.tmdb_id_de_texto(txt)
    if not tid:
        dados = ext._tmdb('/search/tv', ctx.chave_tmdb, query=txt, language='pt-BR') or {}
        res = (dados.get('results') or [])[:5]
        if not res:
            return f'Nao achei "{txt}" no TMDB.', False
        exatos = [x for x in res if ext.norm(x.get('name')) == ext.norm(txt) or ext.norm(x.get('original_name')) == ext.norm(txt)]
        if len(res) == 1 or len(exatos) == 1:
            tid = (exatos or res)[0]['id']
        else:
            opc = ' '.join(w for w, on in (('esposa', esposa), ('streaming', stream), ('visto', visto)) if on)
            ctx.markup = _mk(*[[(f"{x.get('name') or x.get('original_name')} ({(x.get('first_air_date') or '')[:4] or 's/ano'})",
                                 f"a:{x['id']}")] for x in res], MENU_RODAPE)
            return 'Achei mais de uma, toque na certa:', False
    for k, est in pdb.ler_estado(ctx.db).items():
        if str((est or {}).get('tmdb') or '') == str(tid) and k in ctx.series:
            return f'Essa serie ja esta no controle como "{ctx.series[k][0]}".', False
    f = ext.tmdb_ficha_serie(tid, ctx.chave_tmdb)
    nome = re.sub(r'\s*[:/\\*?"<>|]+\s*', ' ', f['nome']).strip()
    db = ctx.db
    with pdb.conexao(db) as c:
        conhecidas = {ext.chave_serie(x['serie']) for x in c.execute('SELECT serie FROM grupos')}
    if ext.chave_serie(nome) in conhecidas and f['ano']:
        nome = f"{nome} ({f['ano']})"
    if nome.lower() in pdb.chaves_conhecidas(db, 'grupos'):
        return f'"{nome}" ja esta no controle.', False
    grupos = sorted({v for v in pdb.ler_dict(db, 'grupos').values() if v})
    grupo = next((g for g in grupos if 'esposa' in g.lower()), 'Eu e Esposa') if esposa else ('Eu' if 'Eu' in grupos or not grupos else
                                                                                                  next((g for g in grupos if 'esposa' not in g.lower()), grupos[0]))
    pasta_bk = os.path.join(ctx.L.dir_cfg(ctx.pasta), 'backups')
    os.makedirs(pasta_bk, exist_ok=True)
    pdb.copiar_banco(db, os.path.join(pasta_bk, f'padronizar_antes_de_adicionar_{datetime.now():%Y%m%d_%H%M%S}.db'))
    with pdb.conexao(db) as c:
        c.execute('INSERT OR IGNORE INTO grupos (chave, serie, valor, ativo) VALUES (?, ?, ?, 1)', (nome.lower(), nome, grupo))
    est = pdb.ler_estado(db).get(nome.lower()) or {}
    est['tmdb'] = tid
    pdb.gravar_estado(db, {nome.lower(): est})
    if stream:
        fl = _lista(pdb.ler_dict(db, 'config'), 'series_streaming') | {nome.lower()}
        pdb.gravar_config(db, 'series_streaming', '|'.join(sorted(fl)))
    extra = ''
    try:
        _ok, erros, novos = ext.atualizar_calendario(db, [nome], ctx.chave_tmdb, pdb.ler_estado(db))
        if novos:
            pdb.gravar_estado(db, novos)
        cal = pdb.ler_calendario(db)
        try:
            ext.atualizar_streaming(db, [nome], ctx.chave_tmdb, pdb.ler_estado(db), cal)
        except ext.ErroExterno:
            pass
        c = cal.get(nome.lower())
        if visto and c and c.get('ult_t') and c.get('ult_e'):
            pdb.backup_tabela(db, 'ultimos_vistos')
            pdb.salvar_linha(db, 'ultimos_vistos', nome, f"S{int(c['ult_t']):02d}E{int(c['ult_e']):02d}", 1, None)
            extra = f" Ultimo visto definido em S{int(c['ult_t']):02d}E{int(c['ult_e']):02d}."
        if erros:
            extra += ' Calendario: ' + '; '.join(t for _n, t in erros)
    except Exception as e:
        extra = f' (calendario nao atualizado: {e})'
    return (f'"{nome}" adicionada ao grupo "{grupo}"' + (' (streaming)' if stream else '') +
            f" - TMDB {tid}, {f['temporadas']} temporada(s), {f['situacao'] or 'sem status'}.{extra}"), True


# ---------------------------------------------------------------- despacho
def _com_menu(markup):
    """Garante o botao de voltar ao menu em qualquer tela (menos no proprio menu)."""
    if not markup:
        return _mk(MENU_RODAPE)
    linhas = markup.get('inline_keyboard')
    if linhas is None:
        return markup
    if any(b.get('callback_data') == 'm:m' for ln in linhas for b in ln) or markup is MENU_INLINE:
        return markup
    return {'inline_keyboard': linhas + [[{'text': MENU_RODAPE[0][0], 'callback_data': MENU_RODAPE[0][1]}]]}


def _fim(ctx, resp, mudou):
    return [(resp, _com_menu(ctx.markup))], mudou


def _resultados_tmdb(ctx, nome):
    """Botoes com os resultados do TMDB para o nome (usado em 'Procurar no TMDB e adicionar')."""
    if not ctx.chave_tmdb:
        return 'Defina TMDB_API_KEY no .env para adicionar series.', False
    res = ((ext._tmdb('/search/tv', ctx.chave_tmdb, query=nome, language='pt-BR') or {}).get('results') or [])[:6]
    if not res:
        return f'Nao achei "{nome}" no TMDB.', False
    ctx.markup = _mk(*[[(f"{x.get('name') or x.get('original_name')} ({(x.get('first_air_date') or '')[:4] or 's/ano'})",
                         f"a:{x['id']}")] for x in res], MENU_RODAPE)
    return 'Toque na serie certa:', False


def _escolha_grupo(ctx, tid):
    try:
        f = ext.tmdb_ficha_serie(tid, ctx.chave_tmdb)
        titulo = f"{f['nome']}" + (f" ({f['ano']})" if f['ano'] else '')
    except Exception:
        titulo = f'TMDB {tid}'
    ctx.markup = _mk([('Eu', f'A:{tid}:00'), ('Eu e Esposa', f'A:{tid}:10')],
                     [('Eu - streaming', f'A:{tid}:01'), ('Eu e Esposa - streaming', f'A:{tid}:11')], MENU_RODAPE)
    return f'{titulo}\nEm qual grupo adicionar?', False


def processar_ex(L, pasta, envs, texto, antigo=False):
    """Trata UMA mensagem. Devolve ([(texto, botoes)], mudou_algo). antigo=True: mensagem velha, nao grava nada."""
    t = (texto or '').strip()
    if not t:
        return [('Nao entendi. Toque em Menu.', MENU_INLINE)], False
    if not t.startswith('/'):                                    # texto livre = procurar a serie
        ctx = Ctx(L, pasta, envs)
        return _fim(ctx, *cmd_busca(ctx, t))
    m = re.match(r'^/(\w+)(?:@\w+)?\s*(.*)$', t, re.S)
    if not m:
        return [('Nao entendi. Toque em Menu.', MENU_INLINE)], False
    cmd, args = m.group(1).lower(), m.group(2).strip()
    cmd = {'help': 'ajuda', 'proximos': 'assistir', 's': 'serie', 'v': 'visto', 'estatisticas': 'stats',
           'lancamentos': 'semana', 'undo': 'desfazer', 'adicionar': 'add'}.get(cmd, cmd)
    if cmd == 'start':
        return [('Use os botoes abaixo ou /ajuda.', SEM_TECLADO), (AJUDA, MENU_INLINE)], False
    if cmd == 'ajuda':
        return [(AJUDA, MENU_INLINE)], False
    if cmd == 'menu':
        return [('Menu:', MENU_INLINE)], False
    if cmd == 'buscar' and not args:
        return [('Mande o nome (ou parte do nome) da serie.', _mk(MENU_RODAPE))], False
    if cmd == 'add' and not args:
        return [('Para adicionar, mande: /add nome da serie  (ou /add id|link do TMDB).\nOpcoes no fim: esposa, streaming, visto.',
                 _mk(MENU_RODAPE))], False
    if cmd in COMANDOS_QUE_GRAVAM and antigo:
        return [('Esse comando e antigo (o programa estava fechado). Mande de novo se ainda quiser.', _mk(MENU_RODAPE))], False
    if cmd not in COMANDOS_QUE_GRAVAM | {'assistir', 'serie', 'semana', 'stats', 'buscar'}:
        return [(f'Comando /{cmd} desconhecido. Toque em Menu ou mande /ajuda.', _mk(MENU_RODAPE))], False
    ctx = Ctx(L, pasta, envs)
    if cmd == 'assistir':
        return _fim(ctx, *cmd_assistir(ctx))
    if cmd == 'serie':
        return _fim(ctx, *cmd_serie(ctx, args))
    if cmd == 'buscar':
        return _fim(ctx, *cmd_busca(ctx, args))
    if cmd == 'semana':
        return _fim(ctx, *cmd_semana(ctx))
    if cmd == 'stats':
        return _fim(ctx, *cmd_stats(ctx))
    if cmd == 'visto':
        return _fim(ctx, *cmd_marcar(ctx, args, 'visto'))
    if cmd == 'ate':
        return _fim(ctx, *cmd_marcar(ctx, args, 'ate'))
    if cmd == 'temporada':
        return _fim(ctx, *cmd_temporada(ctx, args))
    if cmd == 'desfazer':
        return _fim(ctx, *cmd_desfazer(ctx))
    return _fim(ctx, *cmd_add(ctx, args))


def processar(L, pasta, envs, texto, antigo=False):
    """Versao simples (so o texto): (resposta, mudou_algo)."""
    msgs, mud = processar_ex(L, pasta, envs, texto, antigo)
    return '\n\n'.join(t for t, _m in msgs), mud


def _serie_por_id(ctx, ident):
    return next((ctx.por_chave[k] for k in ctx.series if _id(k) == ident and k in ctx.por_chave), None)


def tratar_botao(L, pasta, envs, data):
    """Toque num botao (callback_data). Devolve ([(texto, botoes)], mudou_algo)."""
    ctx = Ctx(L, pasta, envs)
    tipo, _, resto = data.partition(':')
    if tipo == 'm':
        if resto == 'm':
            return [('Menu:', MENU_INLINE)], False
        if resto == 'a':
            return _fim(ctx, *cmd_assistir(ctx))
        if resto == 's':
            return _fim(ctx, *cmd_semana(ctx))
        if resto == 't':
            return _fim(ctx, *cmd_stats(ctx))
        if resto == 'd':
            return _fim(ctx, *cmd_desfazer(ctx))
        if resto == 'b':
            return [('Mande o nome (ou parte do nome) da serie.', _mk(MENU_RODAPE))], False
        if resto == 'n':
            return [('Mande o nome da serie para eu procurar no TMDB, assim: /add nome da serie\n(ou /add id|link; opcoes no fim: esposa, streaming, visto).',
                     _mk(MENU_RODAPE))], False
    elif tipo in ('f', 'v'):
        r = _serie_por_id(ctx, resto)
        if not r:
            return [('Nao achei essa serie (mudou?). Toque em Assistir agora.', _mk([('Assistir agora', 'm:a')] + MENU_RODAPE))], False
        if tipo == 'f':
            return _fim(ctx, *cmd_serie(ctx, r['serie']))
        return _fim(ctx, *cmd_marcar(ctx, r['serie'], 'visto'))
    elif tipo == 'p':
        return _fim(ctx, *_resultados_tmdb(ctx, resto))
    elif tipo == 'a' and resto.isdigit():
        return _fim(ctx, *_escolha_grupo(ctx, int(resto)))
    elif tipo == 'A':
        tid, _, gs = resto.partition(':')
        if tid.isdigit() and len(gs) == 2:
            return _fim(ctx, *cmd_add(ctx, f"{tid}{' esposa' if gs[0] == '1' else ''}{' streaming' if gs[1] == '1' else ''}"))
    return [('Botao nao reconhecido.', _mk(MENU_RODAPE))], False


def _responder(cfg_tg, chat, msgs, editar=None):
    """Envia as mensagens (texto, botoes). editar = id da mensagem do botao tocado: a 1a substitui ela (sem encher o chat)."""
    for i, (texto, markup) in enumerate(msgs):
        partes = av._partes(texto) or ['(vazio)']
        for j, parte in enumerate(partes):
            extra = {'reply_markup': markup} if markup and j == len(partes) - 1 else {}
            if editar and i == 0 and j == 0 and len(partes) == 1 and (not markup or 'inline_keyboard' in markup):
                try:
                    av._tg(cfg_tg['token'], 'editMessageText', chat_id=chat, message_id=editar, text=parte, disable_web_page_preview=True, **extra)
                    continue
                except ext.ErroExterno:
                    pass                                          # igual ao anterior / mensagem antiga: manda uma nova
            av._tg(cfg_tg['token'], 'sendMessage', chat_id=chat, text=parte, disable_web_page_preview=True, **extra)


def _confirmar_toque(token, cid):
    """answerCallbackQuery em paralelo: tira o 'relogio' do botao sem atrasar a resposta."""
    def f():
        try:
            av._tg(token, 'answerCallbackQuery', callback_query_id=cid)
        except ext.ErroExterno:
            pass
    threading.Thread(target=f, daemon=True).start()


def atender(L, pasta, envs, log=None, agora=None, espera=0):
    """Le as mensagens e toques em botoes novos do bot e responde. Devolve (tratados, mudou_algo). Nunca levanta erro de rede.
    espera = segundos de espera longa no Telegram (0 = so olha e volta; ate 25): com espera a mensagem e atendida assim que chega."""
    log = log or (lambda t: None)
    tg = av.telegram_cfg(envs)
    if not tg or not av._sim(ext.pega_env(envs, 'TELEGRAM_COMANDOS'), True):
        return 0, False
    db = L.banco(pasta)
    av.definir_proxy(ext.pega_env(envs, 'TELEGRAM_PROXY'))
    try:
        if not pdb.meta_ler(db, 'bot_menu_v2'):                 # lista de comandos do Telegram: se falhar, nao trava o bot
            try:
                av._tg(tg['token'], 'setMyCommands', commands=[{'command': c, 'description': d} for c, d in MENU])
                av._tg(tg['token'], 'setChatMenuButton', menu_button={'type': 'commands'})
            except ext.ErroExterno as e:
                log(f'Bot: nao consegui registrar o menu de comandos ({e}); sigo sem ele.')
            pdb.meta_gravar(db, 'bot_menu_v2', '1')
        if not pdb.meta_ler(db, 'bot_sem_teclado_v1'):          # uma vez: remove o teclado fixo que ficou no chat
            for chat in tg['chats']:
                try:
                    av._tg(tg['token'], 'sendMessage', chat_id=chat, text='Teclado fixo removido. Use /menu para os botoes.', reply_markup=SEM_TECLADO)
                except ext.ErroExterno as e:
                    log(f'Bot: nao consegui remover o teclado fixo ({e}).')
            pdb.meta_gravar(db, 'bot_sem_teclado_v1', '1')
        corpo = {'timeout': max(0, min(int(espera), 25)), 'limit': 20, 'allowed_updates': ['message', 'callback_query']}
        off = pdb.meta_ler(db, 'bot_offset')
        if off:
            corpo['offset'] = int(off)
        ups = av._tg(tg['token'], 'getUpdates', **corpo) or []
    except ext.ErroExterno as e:
        if '409' not in str(e):                                 # 409 = outro programa esta lendo o bot agora: tudo bem
            log(f'Bot: {e}')
        return 0, False
    global _AVISOU
    if not _AVISOU:
        _AVISOU = True
        log(f'Bot: atendendo comandos e botoes (versao {VERSAO}).')
    n, mudou = 0, False
    agora = agora or time.time()
    for u in ups:
        pdb.meta_gravar(db, 'bot_offset', u['update_id'] + 1)   # confirma antes de tratar: um comando nunca roda duas vezes
        cb = u.get('callback_query')
        msg = (cb or {}).get('message') or u.get('message') or {}
        chat = str((msg.get('chat') or {}).get('id', ''))
        texto = (cb or {}).get('data') if cb else msg.get('text')
        if not texto or chat not in tg['chats']:
            if texto:
                log(f'Bot: mensagem de chat nao autorizado ({chat}) ignorada.')
            continue
        t0 = time.time()
        if cb:
            _confirmar_toque(tg['token'], cb['id'])                                          # tira o "relogio" do botao
            idade = 0
        else:
            idade = agora - float(msg.get('date') or agora)
            if idade > IDADE_MAX_LER:
                continue
        try:
            if cb:
                msgs, mud = tratar_botao(L, pasta, envs, texto)
            else:
                msgs, mud = processar_ex(L, pasta, envs, texto, antigo=idade > IDADE_MAX_GRAVAR)
        except Exception as e:
            msgs, mud = [(f'Deu erro: {e}', _mk(MENU_RODAPE))], False
            try:
                L.registrar_erro(pasta, 'bot', traceback.format_exc())
            except Exception:
                pass
        try:
            _responder(tg, chat, msgs, editar=msg.get('message_id') if cb else None)
        except ext.ErroExterno as e:
            log(f'Bot: nao consegui responder: {e}')
        n += 1
        mudou = mudou or mud
        log(f'Bot: {texto.split()[0]} -> {"gravou" if mud else "ok"} ({int((time.time() - t0) * 1000)} ms)')
    if mudou:
        try:
            pdb.meta_gravar(db, 'bot_mudou_em', str(time.time()))          # a janela (outro processo) ve isto e atualiza as abas
        except Exception:
            pass
    return n, mudou
