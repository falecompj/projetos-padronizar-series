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
import html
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
import teclado_baixo

VERSAO = '2026.12.17-mensagens'
_AVISOU = False

AJUDA = (
    '📺 Controle de séries\n\n'
    'Atalhos\n'
    '/menu  botões\n'
    '/assistir  o que há para ver agora\n'
    '/semana  lançamentos dos próximos 7 dias\n'
    '/stats  estatísticas\n\n'
    'Séries\n'
    '/serie nome  ficha da série\n'
    '/visto nome  marca o próximo episódio\n'
    '/visto nome S02E05  marca até esse episódio\n'
    '/ate nome S02E05  idem (se for anterior, volta)\n'
    '/temporada nome 2  marca a temporada inteira\n'
    '/desfazer  desfaz a última marcação\n'
    '/encerrar nome  encerra a série\n'
    '/reabrir nome  volta a acompanhar\n'
    '/add nome  inclui a série (no fim: esposa, streaming, visto)\n\n'
    'Dica: mande só o nome da série para procurar.')

MENU = [('menu', 'Menu com botões'), ('buscar', 'Procurar uma série'), ('assistir', 'O que há para assistir agora'), ('serie', 'Ficha de uma série'),
        ('visto', 'Marcar próximo episódio visto'), ('ate', 'Marcar até um episódio'), ('temporada', 'Marcar temporada inteira'),
        ('desfazer', 'Desfazer última marcação'), ('semana', 'Lançamentos da semana'), ('stats', 'Estatísticas do mês'),
        ('add', 'Adicionar série'), ('ajuda', 'Lista de comandos')]

COMANDOS_QUE_GRAVAM = {'visto', 'ate', 'temporada', 'desfazer', 'add', 'encerrar', 'reabrir'}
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
        self.eps = eps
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


MENU_RODAPE = [('⬅ Menu', 'm:m')]       # botao 'voltar ao menu' (em todas as telas)
MENU_INLINE = _mk([('▶ Assistir agora', 'm:a'), ('🗓 Lançamentos', 'm:s')],
                  [('📊 Estatísticas', 'm:t'), ('↩ Desfazer última', 'm:d')],
                  [('🔎 Buscar série', 'm:b'), ('➕ Adicionar série', 'm:n')])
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
        return None, 'Diga o nome da série. Ex.: /visto Outlander'
    ks = achar(nome, ctx.series)
    if not ks:
        return None, f'🔎 Não achei "{nome.strip()}" no controle.'
    if len(ks) > 1:
        ctx.markup = _mk(*[[(ctx.series[k][0], 'f:' + _id(k))] for k in ks[:12]], MENU_RODAPE)
        return None, 'Mais de uma série combina. Toque na que você quer:'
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
_TEMP = {}                        # chave -> (quando, temporadas): o TMDB e consultado no maximo 1x por hora por serie


def _temporadas(ctx, r):
    """Temporadas do TMDB [{'t','eps':[(e, data)]}] ou [] (sem chave/rede). Guarda a contagem por temporada na config."""
    if not ctx.chave_tmdb:
        return []
    guardado = _TEMP.get(r['chave'])
    if guardado and time.time() - guardado[0] < 3600:
        return guardado[1]
    try:
        tid = ext.tmdb_id_da_serie(r['serie'], pdb.ler_estado(ctx.db), ctx.cal, ctx.chave_tmdb)
        temporadas = ext.tmdb_temporadas(tid, ctx.chave_tmdb) if tid else []
    except Exception:
        return []
    if temporadas:
        _TEMP[r['chave']] = (time.time(), temporadas)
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
            return 'Informe o episódio. Ex.: /ate Outlander S02E05', False
        prox, texto, disp = ctx.proximo(r)
        if not prox or not disp:
            return f"ℹ {r['serie']}: nada novo para marcar." + (f'\n{texto}' if texto else ''), False
        novo = prox
    else:
        novo = ep
        temporadas = _temporadas(ctx, r)
        if temporadas and novo > antigo and novo[1] not in _lancados(temporadas, hoje).get(novo[0], []):
            return f"⚠ {r['serie']}: {_se(novo)} ainda não foi lançado (ou não existe).", False
    if novo == antigo:
        return f"ℹ {r['serie']}: já estava em {_se(novo)}.", False
    antigo, qtd, tirados = gravar_posicao(ctx, r, novo, temporadas)
    ctx.markup = _mk([('↩ Desfazer', 'm:d'), ('📄 Ficha', 'f:' + _id(r['chave']))], [('⬅ Lista', 'm:a')] + MENU_RODAPE)
    de = _se(antigo) if antigo != (0, 0) else 'nada visto'
    if novo < antigo:
        return f"↩ {r['serie']}\n   voltou de {de} para {_se(novo)}\n   {tirados} marcação(ões) saiu(ram) das estatísticas", True
    return f"✔ {r['serie']}\n   marcada até {_se(novo)}  (antes: {de})\n   {qtd} episódio(s) nas estatísticas", True


def cmd_temporada(ctx, args):
    m = re.search(r'(\d{1,2})\s*$', args.strip())
    if not m:
        return 'Use: /temporada nome número. Ex.: /temporada Outlander 2', False
    n = int(m.group(1))
    r, erro = _escolher(ctx, args[:m.start()])
    if erro:
        return erro, False
    temporadas = _temporadas(ctx, r)
    if not temporadas:
        return '⚠ Preciso do TMDB (TMDB_API_KEY no .env e internet) para saber os episódios da temporada.', False
    lanc = _lancados(temporadas, date.today().strftime('%Y-%m-%d')).get(n, [])
    if not lanc:
        return f"⚠ {r['serie']}: a temporada {n} não tem episódio lançado.", False
    novo = (n, max(lanc))
    antigo = _pos(r['visto'])
    if novo == antigo:
        return f"ℹ {r['serie']}: já estava em {_se(novo)}.", False
    antigo, qtd, tirados = gravar_posicao(ctx, r, novo, temporadas)
    ctx.markup = _mk([('↩ Desfazer', 'm:d'), ('📄 Ficha', 'f:' + _id(r['chave']))], MENU_RODAPE)
    return (f"✔ {r['serie']}\n   temporada {n} marcada (agora em {_se(novo)})\n   {qtd} episódio(s) nas estatísticas"
            + (f' · {tirados} saiu(ram)' if tirados else '')), True


def cmd_desfazer(ctx):
    try:
        u = json.loads(pdb.meta_ler(ctx.db, 'bot_desfazer') or '')
    except ValueError:
        u = None
    if not u:
        return 'ℹ Nada para desfazer.', False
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
    return f"↩ {nome}\n   voltou para {_se(antigo) if antigo != (0, 0) else 'nada visto'}", True


# ---------------------------------------------------------------- consultas
def cmd_assistir(ctx):
    stream, arquivo, botoes = [], [], []      # so entra serie com episodio disponivel para ver
    for r in ctx.rows:
        if r['status'] != 'acompanhando' or r['categoria'] != ext.CAT_ASSISTIR:
            continue
        prox, texto, disp = ctx.proximo(r)
        onde = ctx.onde(r['chave'], 3)
        if r['chave'] in ctx.streams:
            if disp and prox:
                stream.append(f"• {r['serie']}  {_se(prox)}" + (f'  · {onde}' if onde else ''))
                botoes.append((f"{r['serie']} {_se(prox)}", r['chave']))
        elif prox:
            arquivo.append(f"• {r['serie']}  {_se(prox)}" + (f"  (+{r['na_fila'] - 1} na fila)" if r['na_fila'] > 1 else ''))
            botoes.append((f"{r['serie']} {_se(prox)}", r['chave']))
    partes = ['📺 PARA ASSISTIR AGORA']
    if stream:
        partes.append(f'📡 Streaming ({len(stream)})\n' + '\n'.join(stream))
    if arquivo:
        partes.append(f'💾 Prontas na pasta ({len(arquivo)})\n' + '\n'.join(arquivo))
    if botoes:
        partes.append('👇 Toque numa série para marcar ou ver a ficha.')
    bts = [(t, 'f:' + _id(k)) for t, k in botoes[:40]]
    ctx.markup = _mk(*[bts[i:i + 2] for i in range(0, len(bts), 2)], MENU_RODAPE)      # duas colunas
    return ('\n\n'.join(partes) if botoes else '🎉 Nada para assistir agora.'), False


def cmd_serie(ctx, args):
    r, erro = _escolher(ctx, args)
    if erro:
        return erro, False
    k = r['chave']
    prox, texto, disp = ctx.proximo(r)
    cat = r['categoria'].split(' /')[0]
    linhas = [f"📺 {r['serie']}",
              f"👥 {r['grupo']}  ·  {r['status']}  ·  {cat}" + ('  ·  📡 streaming' if k in ctx.streams else ''), '',
              '✔ Último visto: ' + (_se(_pos(r['visto'])) if r['visto'] else '-')]
    if prox:
        linhas.append('⏭ Próximo: ' + _se(prox) + ('' if disp else '  (ainda não disponível)'))
    elif texto:
        linhas.append('⏭ ' + texto)
    if r['lanca']:
        linhas.append('🗓 Próximo lançamento: ' + r['lanca'])
    if r['alerta']:
        linhas.append('🔔 ' + r['alerta'])
    onde = ctx.onde(k)
    if onde:
        linhas.append('📍 Onde assistir: ' + onde)
    ctx.markup = _botoes_ficha(ctx, r, prox, disp)
    return '\n'.join(linhas), False


def disponiveis(ctx, r):
    """Episodios ainda nao vistos que ja da para assistir, em ordem: streaming = lancados (TMDB/calendario); demais = prontos na pasta."""
    k = r['chave']
    prox, _texto, disp = ctx.proximo(r)
    if not prox or not disp:
        return []
    antigo = _pos(r['visto'])
    if k not in ctx.streams:
        return sorted({(e['temporada'], e['episodio']) for e in ctx.eps if e['serie'].lower() == k and e.get('tem_video')
                       and not e.get('baixando') and (not r['visto'] or (e['temporada'], e['episodio']) > antigo)}) or [prox]
    temporadas = _temporadas(ctx, r)
    if temporadas:
        lanc = _lancados(temporadas, date.today().strftime('%Y-%m-%d'))
        lista = sorted((t, e) for t, es in lanc.items() for e in es if t > 0 and (t, e) >= prox)
    else:                                               # sem TMDB: ate o ultimo do calendario, na mesma temporada
        c = ctx.cal.get(k) or {}
        lista = [(prox[0], e) for e in range(prox[1], c['ult_e'] + 1)] if c.get('ult_t') == prox[0] else []
    return lista or [prox]


def _bt_marcar(k, ep, texto=None):
    return (texto or f'✔ Marcar {_se(ep)} como visto', f'y:{_id(k)}:{ep[0]}:{ep[1]}')


def _bt_ep(k, ep, texto):
    return (texto, f'x:{_id(k)}:{ep[0]}:{ep[1]}')


def cmd_escolher_ep(ctx, r, ep):
    """Tela para avancar/voltar entre os episodios disponiveis e marcar ate o escolhido."""
    k, lista = r['chave'], disponiveis(ctx, r)
    if not lista:
        ctx.markup = _mk([('📄 Ficha', 'f:' + _id(k)), ('⬅ Lista', 'm:a')])
        return f"ℹ {r['serie']}: nada novo para marcar.", False
    i = lista.index(ep) if ep in lista else 0
    ep = lista[i]
    nav = ([_bt_ep(k, lista[i - 1], f'⏮ {_se(lista[i - 1])}')] if i else []) + \
          ([_bt_ep(k, lista[i + 1], f'⏭ {_se(lista[i + 1])}')] if i + 1 < len(lista) else [])
    ctx.markup = _mk([_bt_marcar(k, ep, f"✔ Marcar {'até ' if i else ''}{_se(ep)}")], nav,
                     [('📄 Ficha', 'f:' + _id(k)), ('⬅ Lista', 'm:a')])
    aviso = f'\nMarca também o(s) {i} anterior(es).' if i else ''
    return f"📺 {r['serie']}\n⏭ Episódio {_se(ep)}  ({i + 1} de {len(lista)} para assistir){aviso}", False


def cmd_encerrar(ctx, r, encerrar=True):
    """Encerra (status 'finalizada') ou reabre a serie. Vale mesmo sem o TMDB marcar como encerrada ou sem ela estar no TMDB."""
    info = pdb.ler_series_info(ctx.db).get(r['chave']) or {}
    status = 'finalizada' if encerrar else 'acompanhando'
    pdb.salvar_series_info(ctx.db, r['serie'], status, info.get('nota'), info.get('obs') or '')
    botao = ('↩ Reabrir série', 'o:' + _id(r['chave'])) if encerrar else ('📄 Ficha', 'f:' + _id(r['chave']))
    ctx.markup = _mk([botao, ('⬅ Lista', 'm:a')] + MENU_RODAPE)
    if encerrar:
        return f"🏁 {r['serie']} encerrada.\nSai do Assistir agora, dos lançamentos e da busca de legendas. Arquivos e histórico ficam como estão.", True
    return f"↩ {r['serie']} reaberta (acompanhando).", True


def _botoes_ficha(ctx, r, prox, disp):
    k = r['chave']
    linhas = []
    if prox and disp:
        linhas.append([(f'✔ Marcar {_se(prox)} como visto', 'v:' + _id(k))])
        lista = disponiveis(ctx, r)
        if len(lista) > 1:
            linhas.append([_bt_ep(k, lista[1], f'⏭ Avançar para {_se(lista[1])}')])
    tid = ((pdb.ler_estado(ctx.db).get(k) or {}).get('tmdb')) or (ctx.cal.get(k) or {}).get('tmdb')
    if tid:
        linhas.append([('🔗 Abrir no TMDB', {'url': f'https://www.themoviedb.org/tv/{tid}?language=pt-BR'})])
    encerrar = ('🏁 Encerrar série', 'e:' + _id(k)) if r['status'] == 'acompanhando' else ('↩ Reabrir série', 'o:' + _id(k))
    linhas.append([encerrar, ('⬅ Lista', 'm:a')] + MENU_RODAPE)
    return _mk(*linhas)


def cmd_busca(ctx, nome):
    """Texto livre = procurar a serie no controle (1 achado: ficha; varios: botoes)."""
    if not achar(nome, ctx.series):
        ctx.markup = _mk([('🔎 Procurar no TMDB e adicionar', 'p:' + nome[:40])], MENU_RODAPE)
        return f'🔎 Não achei "{nome.strip()}" no controle.', False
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
        return f'🗓 Nenhum lançamento conhecido nos próximos {dias} dias.', False
    itens.sort()
    nomes = ['seg', 'ter', 'qua', 'qui', 'sex', 'sáb', 'dom']
    L, ultimo = [f'🗓 LANÇAMENTOS · próximos {dias} dias'], None
    for d, n, se, s in itens:
        if d != ultimo:
            quando = 'hoje' if d == hoje else ('amanhã' if (d - hoje).days == 1 else nomes[d.weekday()])
            L += ['', f'{quando} · {d:%d/%m}']
            ultimo = d
        L.append(f"  • {n}  {se}" + ('  📡' if s else ''))
    if any(s for *_x, s in itens):
        L += ['', '📡 = streaming']
    return '\n'.join(L), False


def _pre(linhas):
    """Bloco monoespaçado (alinha colunas). O texto é escapado; a mensagem vira HTML (veja _responder)."""
    return '<pre>' + html.escape('\n'.join(linhas), quote=False) + '</pre>'


def cmd_stats(ctx):
    st = ext.estatisticas(pdb.episodios_assistidos(ctx.db))
    meses = ['', 'janeiro', 'fevereiro', 'março', 'abril', 'maio', 'junho', 'julho', 'agosto', 'setembro', 'outubro', 'novembro', 'dezembro']
    resumo = [f"{'Este mês':<10}{st['mes_atual']:>5} ep", f"{'30 dias':<10}{st['ultimos_30']:>5} ep", f"{'Total':<10}{st['total']:>5} ep"]
    top = st['series'].most_common(5)
    L = ['📊 ESTATÍSTICAS', _pre(resumo)]
    if top:
        w = min(24, max(len(n) for n, _q in top))
        L += ['', '🏆 Mais vistas', _pre([f"{i}. {n[:w]:<{w}} {q:>3}" for i, (n, q) in enumerate(top, 1)])]
    ult = st['por_mes'][-4:]
    if any(q for _m, q in ult):
        maximo = max(q for _m, q in ult)
        L += ['', '📅 Últimos meses', _pre([f"{m[5:7]}/{m[:4]} {q:>3} " + ('█' * max(1, round(q / maximo * 12)) if q else '·') for m, q in ult])]
    return '\n'.join(L), False


# ---------------------------------------------------------------- /add
def cmd_add(ctx, args):
    if not ctx.chave_tmdb:
        return '⚠ Defina TMDB_API_KEY no .env para adicionar séries.', False
    txt = args.strip()
    baixo = ' ' + txt.lower() + ' '
    stream = bool(re.search(r'\bstream(ing)?\b', baixo))
    visto = bool(re.search(r'\b(visto|assistida|tudo)\b', baixo))
    esposa = bool(re.search(r'\besposa\b', baixo))
    txt = re.sub(r'\b(stream(ing)?|visto|assistida|tudo|esposa|eu e)\b', ' ', txt, flags=re.I)
    txt = re.sub(r'\s+', ' ', txt).strip()
    if not txt:
        return 'Use: /add nome da série  ou  /add 272418\nOpções no fim: esposa, streaming, visto', False
    tid = ext.tmdb_id_de_texto(txt)
    if not tid:
        dados = ext._tmdb('/search/tv', ctx.chave_tmdb, query=txt, language='pt-BR') or {}
        res = (dados.get('results') or [])[:5]
        if not res:
            return f'🔎 Não achei "{txt}" no TMDB.', False
        exatos = [x for x in res if ext.norm(x.get('name')) == ext.norm(txt) or ext.norm(x.get('original_name')) == ext.norm(txt)]
        if len(res) == 1 or len(exatos) == 1:
            tid = (exatos or res)[0]['id']
        else:
            opc = ' '.join(w for w, on in (('esposa', esposa), ('streaming', stream), ('visto', visto)) if on)
            ctx.markup = _mk(*[[(f"{x.get('name') or x.get('original_name')} ({(x.get('first_air_date') or '')[:4] or 's/ano'})",
                                 f"a:{x['id']}")] for x in res], MENU_RODAPE)
            return '🔎 Achei mais de uma. Toque na certa:', False
    for k, est in pdb.ler_estado(ctx.db).items():
        if str((est or {}).get('tmdb') or '') == str(tid) and k in ctx.series:
            return f'ℹ Essa série já está no controle como "{ctx.series[k][0]}".', False
    f = ext.tmdb_ficha_serie(tid, ctx.chave_tmdb)
    nome = re.sub(r'\s*[:/\\*?"<>|]+\s*', ' ', f['nome']).strip()
    db = ctx.db
    with pdb.conexao(db) as c:
        conhecidas = {ext.chave_serie(x['serie']) for x in c.execute('SELECT serie FROM grupos')}
    if ext.chave_serie(nome) in conhecidas and f['ano']:
        nome = f"{nome} ({f['ano']})"
    if nome.lower() in pdb.chaves_conhecidas(db, 'grupos'):
        return f'ℹ "{nome}" já está no controle.', False
    grupos = sorted({v for v in pdb.ler_dict(db, 'grupos').values() if v})
    grupo = next((g for g in grupos if 'esposa' in g.lower()), 'Eu e Esposa') if esposa else ('Eu' if 'Eu' in grupos or not grupos else
                                                                                                  next((g for g in grupos if 'esposa' not in g.lower()), grupos[0]))
    pasta_bk = os.path.join(ctx.L.dir_cfg(ctx.pasta), 'backup')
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
            extra = f"\n   Último visto: S{int(c['ult_t']):02d}E{int(c['ult_e']):02d}"
        if erros:
            extra += '\n   ⚠ Calendário: ' + '; '.join(t for _n, t in erros)
    except Exception as e:
        extra = f'\n   ⚠ Calendário não atualizado: {e}'
    return (f'✔ "{nome}" adicionada\n   grupo: {grupo}' + ('  ·  📡 streaming' if stream else '') +
            f"\n   TMDB {tid}  ·  {f['temporadas']} temporada(s)  ·  {f['situacao'] or 'sem status'}{extra}"), True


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
        return '⚠ Defina TMDB_API_KEY no .env para adicionar séries.', False
    res = ((ext._tmdb('/search/tv', ctx.chave_tmdb, query=nome, language='pt-BR') or {}).get('results') or [])[:6]
    if not res:
        return f'🔎 Não achei "{nome}" no TMDB.', False
    ctx.markup = _mk(*[[(f"{x.get('name') or x.get('original_name')} ({(x.get('first_air_date') or '')[:4] or 's/ano'})",
                         f"a:{x['id']}")] for x in res], MENU_RODAPE)
    return '🔎 Toque na série certa:', False


def _escolha_grupo(ctx, tid):
    try:
        f = ext.tmdb_ficha_serie(tid, ctx.chave_tmdb)
        titulo = f"{f['nome']}" + (f" ({f['ano']})" if f['ano'] else '')
    except Exception:
        titulo = f'TMDB {tid}'
    ctx.markup = _mk([('Eu', f'A:{tid}:00'), ('Eu e Esposa', f'A:{tid}:10')],
                     [('Eu · 📡 streaming', f'A:{tid}:01'), ('Eu e Esposa · 📡 streaming', f'A:{tid}:11')], MENU_RODAPE)
    return f'➕ {titulo}\nEm qual grupo adicionar?', False


def processar_ex(L, pasta, envs, texto, antigo=False):
    """Trata UMA mensagem. Devolve ([(texto, botoes)], mudou_algo). antigo=True: mensagem velha, nao grava nada."""
    t = (texto or '').strip()
    if not t:
        return [('Não entendi. Escolha uma opção ou mande /ajuda.', MENU_INLINE)], False
    if not t.startswith('/'):                                    # texto livre = procurar a serie
        ctx = Ctx(L, pasta, envs)
        return _fim(ctx, *cmd_busca(ctx, t))
    m = re.match(r'^/(\w+)(?:@\w+)?\s*(.*)$', t, re.S)
    if not m:
        return [('Não entendi. Escolha uma opção ou mande /ajuda.', MENU_INLINE)], False
    cmd, args = m.group(1).lower(), m.group(2).strip()
    cmd = {'help': 'ajuda', 'proximos': 'assistir', 's': 'serie', 'v': 'visto', 'estatisticas': 'stats',
           'lancamentos': 'semana', 'undo': 'desfazer', 'adicionar': 'add'}.get(cmd, cmd)
    if cmd == 'start':
        return [('👋 Olá! Use os botões abaixo ou /ajuda.', SEM_TECLADO), (AJUDA, MENU_INLINE)], False
    if cmd == 'ajuda':
        return [(AJUDA, MENU_INLINE)], False
    if cmd == 'menu':
        return [('O que você quer fazer?', MENU_INLINE)], False
    if cmd == 'buscar' and not args:
        return [('🔎 Mande o nome (ou parte do nome) da série.', _mk(MENU_RODAPE))], False
    if cmd == 'add' and not args:
        return [('➕ Para adicionar, mande: /add nome da série  (ou /add id|link do TMDB).\nOpções no fim: esposa, streaming, visto.',
                 _mk(MENU_RODAPE))], False
    if cmd in COMANDOS_QUE_GRAVAM and antigo:
        return [('⏳ Esse comando é antigo (o programa estava fechado). Mande de novo se ainda quiser.', _mk(MENU_RODAPE))], False
    if cmd not in COMANDOS_QUE_GRAVAM | {'assistir', 'serie', 'semana', 'stats', 'buscar'}:
        return [(f'❓ Comando /{cmd} desconhecido. Toque em ⬅ Menu ou mande /ajuda.', _mk(MENU_RODAPE))], False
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
    if cmd in ('encerrar', 'reabrir'):
        r, erro = _escolher(ctx, args)
        return _fim(ctx, erro, False) if erro else _fim(ctx, *cmd_encerrar(ctx, r, cmd == 'encerrar'))
    return _fim(ctx, *cmd_add(ctx, args))


def processar(L, pasta, envs, texto, antigo=False):
    """Versao simples (so o texto): (resposta, mudou_algo)."""
    msgs, mud = processar_ex(L, pasta, envs, texto, antigo)
    return html.unescape(re.sub(r'</?pre>', '', '\n\n'.join(t for t, _m in msgs))), mud


def _serie_por_id(ctx, ident):
    return next((ctx.por_chave[k] for k in ctx.series if _id(k) == ident and k in ctx.por_chave), None)


def _marcar_e_seguir(ctx, r, args, modo):
    """Marca e, se sobrou episodio para ver, ja oferece o seguinte."""
    resp, mudou = cmd_marcar(ctx, args, modo)
    if mudou and ctx.markup:
        novo = Ctx(ctx.L, ctx.pasta, ctx.envs)
        r2 = novo.por_chave.get(r['chave'])
        lista = disponiveis(novo, r2) if r2 else []
        if lista:
            extra = [_bt_marcar(r2['chave'], lista[0])]
            linhas = [[{'text': t, 'callback_data': d} for t, d in extra]]
            if len(lista) > 1:
                t, d = _bt_ep(r2['chave'], lista[1], f'⏭ Avançar para {_se(lista[1])}')
                linhas.append([{'text': t, 'callback_data': d}])
            ctx.markup = {'inline_keyboard': linhas + ctx.markup['inline_keyboard']}
    return _fim(ctx, resp, mudou)


def tratar_botao(L, pasta, envs, data):
    """Toque num botao (callback_data). Devolve ([(texto, botoes)], mudou_algo)."""
    ctx = Ctx(L, pasta, envs)
    tipo, _, resto = data.partition(':')
    if tipo == 'm':
        if resto == 'm':
            return [('O que você quer fazer?', MENU_INLINE)], False
        if resto == 'a':
            return _fim(ctx, *cmd_assistir(ctx))
        if resto == 's':
            return _fim(ctx, *cmd_semana(ctx))
        if resto == 't':
            return _fim(ctx, *cmd_stats(ctx))
        if resto == 'd':
            return _fim(ctx, *cmd_desfazer(ctx))
        if resto == 'b':
            return [('🔎 Mande o nome (ou parte do nome) da série.', _mk(MENU_RODAPE))], False
        if resto == 'n':
            return [('➕ Mande o nome da série para eu procurar no TMDB, assim: /add nome da série\n(ou /add id|link; opções no fim: esposa, streaming, visto).',
                     _mk(MENU_RODAPE))], False
    elif tipo in ('x', 'y'):
        ident, _, se = resto.partition(':')
        r = _serie_por_id(ctx, ident)
        t, _, e = se.partition(':')
        if not r or not (t.isdigit() and e.isdigit()):
            return [('🔎 Não achei essa série (mudou?). Toque em Assistir agora.', _mk([('▶ Assistir agora', 'm:a')] + MENU_RODAPE))], False
        if tipo == 'x':
            return _fim(ctx, *cmd_escolher_ep(ctx, r, (int(t), int(e))))
        return _marcar_e_seguir(ctx, r, f"{r['serie']} {_se((int(t), int(e)))}", 'ate')
    elif tipo in ('f', 'v'):
        r = _serie_por_id(ctx, resto)
        if not r:
            return [('🔎 Não achei essa série (mudou?). Toque em Assistir agora.', _mk([('▶ Assistir agora', 'm:a')] + MENU_RODAPE))], False
        if tipo == 'f':
            return _fim(ctx, *cmd_serie(ctx, r['serie']))
        return _marcar_e_seguir(ctx, r, r['serie'], 'visto')
    elif tipo in ('e', 'o'):
        r = _serie_por_id(ctx, resto)
        if not r:
            return [('🔎 Não achei essa série (mudou?). Toque em Assistir agora.', _mk([('▶ Assistir agora', 'm:a')] + MENU_RODAPE))], False
        return _fim(ctx, *cmd_encerrar(ctx, r, tipo == 'e'))
    elif tipo == 'p':
        return _fim(ctx, *_resultados_tmdb(ctx, resto))
    elif tipo == 'a' and resto.isdigit():
        return _fim(ctx, *_escolha_grupo(ctx, int(resto)))
    elif tipo == 'A':
        tid, _, gs = resto.partition(':')
        if tid.isdigit() and len(gs) == 2:
            return _fim(ctx, *cmd_add(ctx, f"{tid}{' esposa' if gs[0] == '1' else ''}{' streaming' if gs[1] == '1' else ''}"))
    return [('❓ Botão não reconhecido.', _mk(MENU_RODAPE))], False


def _responder(cfg_tg, chat, msgs, editar=None):
    """Envia as mensagens (texto, botoes). editar = id da mensagem do botao tocado: a 1a substitui ela (sem encher o chat).
    Texto com <pre> (tabelas) vai como HTML."""
    for i, (texto, markup) in enumerate(msgs):
        partes = av._partes(texto) if '<pre>' not in texto else [texto]
        partes = partes or ['(vazio)']
        for j, parte in enumerate(partes):
            extra = {'reply_markup': markup} if markup and j == len(partes) - 1 else {}
            if '<pre>' in parte:
                extra['parse_mode'] = 'HTML'
            if editar and i == 0 and j == 0 and len(partes) == 1 and (not markup or 'inline_keyboard' in markup):
                try:
                    _tg(cfg_tg['token'], 'editMessageText', chat_id=chat, message_id=editar, text=parte, disable_web_page_preview=True, **extra)
                    continue
                except ext.ErroExterno:
                    pass                                          # igual ao anterior / mensagem antiga: manda uma nova
            _tg(cfg_tg['token'], 'sendMessage', chat_id=chat, text=parte, disable_web_page_preview=True, **extra)


def _tg(token, metodo, **params):
    """av._tg passando pelo teclado_baixo: botoes so abaixo da caixa de texto."""
    envio = teclado_baixo.saida(metodo, params)
    if envio is None:
        return True
    metodo, params = envio
    return av._tg(token, metodo, **params)


def _confirmar_toque(token, cid):
    """answerCallbackQuery em paralelo: tira o 'relogio' do botao sem atrasar a resposta."""
    def f():
        try:
            _tg(token, 'answerCallbackQuery', callback_query_id=cid)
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
        if not pdb.meta_ler(db, 'bot_menu_v3'):                 # lista de comandos do Telegram: se falhar, nao trava o bot
            try:
                _tg(tg['token'], 'setMyCommands', commands=[{'command': c, 'description': d} for c, d in MENU])
                _tg(tg['token'], 'setChatMenuButton', menu_button={'type': 'commands'})
            except ext.ErroExterno as e:
                log(f'Bot: nao consegui registrar o menu de comandos ({e}); sigo sem ele.')
            pdb.meta_gravar(db, 'bot_menu_v3', '1')
        if not pdb.meta_ler(db, 'bot_sem_teclado_v1'):          # uma vez: remove o teclado fixo que ficou no chat
            for chat in tg['chats']:
                try:
                    _tg(tg['token'], 'sendMessage', chat_id=chat, text='Teclado fixo removido. Use /menu para os botoes.', reply_markup=SEM_TECLADO)
                except ext.ErroExterno as e:
                    log(f'Bot: nao consegui remover o teclado fixo ({e}).')
            pdb.meta_gravar(db, 'bot_sem_teclado_v1', '1')
        corpo = {'timeout': max(0, min(int(espera), 25)), 'limit': 20, 'allowed_updates': ['message', 'callback_query']}
        off = pdb.meta_ler(db, 'bot_offset')
        if off:
            corpo['offset'] = int(off)
        ups = _tg(tg['token'], 'getUpdates', **corpo) or []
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
    for u in map(teclado_baixo.entrada, ups):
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
            msgs, mud = [(f'⚠ Deu erro: {e}', _mk(MENU_RODAPE))], False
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
