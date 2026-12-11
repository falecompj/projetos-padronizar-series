"""Banco de dados (SQLite) do Padronizar series.

Substitui os arquivos padronizar_grupos.txt, padronizar_excecoes.txt, padronizar_config.txt, ultimos_vistos.txt,
renomeacao_log.csv, assistidas_log.csv e legendas_estado.json. Tudo fica em UM arquivo: padronizar.db
(na pasta _Organizador). Somente biblioteca padrao (sqlite3).

Na primeira execucao os arquivos antigos sao importados e movidos para _Organizador\\backups\\pre_banco_<data>.
"""
import csv
import json
import os
import re
import shutil
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timedelta

NOME_BANCO = 'padronizar.db'

CAB_CFG = ['# segundos que o video precisa ficar sem alteracao para ser considerado pronto (nao baixando)',
           'segundos_estavel = 180',
           '# idem para legendas (.srt etc.), que sao pequenas e gravadas de uma vez',
           'segundos_estavel_legenda = 10',
           '# sim = <Grupo>\\<Serie>\\episodio (necessario para Jellyfin/Plex agruparem as series); nao = direto no grupo',
           'pasta_por_serie = sim',
           '# sim = baixa sozinha a legenda dos episodios que chegam sem legenda (so com o monitor ligado; credenciais LEGENDAS_* no .env)',
           'legenda_automatica = nao',
           '# minutos entre as rodadas da busca automatica de legendas',
           'legenda_auto_minutos = 30',
           '# horas ate tentar de novo a legenda de um mesmo episodio que ainda nao saiu',
           'legenda_auto_retry_horas = 6',
           '# sim = avisa o Jellyfin (.env JELLYFIN_URL e JELLYFIN_API_KEY) para atualizar a biblioteca depois de mover/baixar',
           'jellyfin_atualizar = sim',
           '# sim = marca como assistida (Lixeira) o que o Jellyfin ja marcou como visto (so com o monitor ligado); nao = so quando voce clicar',
           'jellyfin_baixa_automatica = nao',
           '# horas ate atualizar de novo o calendario de lancamentos (.env TMDB_API_KEY)',
           'calendario_horas = 12']
CAB_EXC = ['# chave (minusculas, sem pontos) = Nome correto. Linhas com # sao comentarios.',
           '# Use apenas para casos que a regra automatica nao acerta.',
           '# exemplo de formato: nome da serie em minusculas = Nome Correto']
CAB_GRUPOS = ['# Em qual grupo (pasta) cada serie fica. Formato:  Nome da Serie = Grupo',
              '# Serie fora desta lista nao e movida (fica na raiz) e o programa avisa.',
              '# Serie nova aparece abaixo, comentada: tire o # e troque ??? pelo grupo.']
CAB_ULT = ['# Ultimo episodio JA ASSISTIDO de cada serie (a aba Legendas procura as legendas dos episodios seguintes).',
           '# Formato:  Nome da Serie = S05E10   (o programa tambem atualiza isso sozinho ao marcar "Assistida").',
           '# Linhas com # sao ignoradas. Series ainda sem informacao aparecem abaixo, comentadas.']

# nome da tabela -> (cabecalho do editor, aceita linhas comentadas?, valor das linhas novas comentadas)
TABELAS = {
    'grupos': (CAB_GRUPOS, True, '???'),
    'excecoes': (CAB_EXC, False, None),
    'ultimos_vistos': (CAB_ULT, True, 'S00E00'),
}
# nomes antigos dos arquivos -> tabela (o editor da tela ainda usa esses nomes)
ARQUIVO_PARA_TABELA = {'padronizar_grupos.txt': 'grupos', 'padronizar_excecoes.txt': 'excecoes',
                       'ultimos_vistos.txt': 'ultimos_vistos'}

ESQUEMA = """
CREATE TABLE IF NOT EXISTS meta (chave TEXT PRIMARY KEY, valor TEXT);
CREATE TABLE IF NOT EXISTS config (chave TEXT PRIMARY KEY, valor TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS grupos (chave TEXT PRIMARY KEY, serie TEXT NOT NULL, valor TEXT NOT NULL,
                                   ativo INTEGER NOT NULL DEFAULT 1);
CREATE TABLE IF NOT EXISTS excecoes (chave TEXT PRIMARY KEY, serie TEXT NOT NULL, valor TEXT NOT NULL,
                                     ativo INTEGER NOT NULL DEFAULT 1);
CREATE TABLE IF NOT EXISTS ultimos_vistos (chave TEXT PRIMARY KEY, serie TEXT NOT NULL, valor TEXT NOT NULL,
                                           ativo INTEGER NOT NULL DEFAULT 1);
CREATE TABLE IF NOT EXISTS renomeacoes (id INTEGER PRIMARY KEY AUTOINCREMENT, data TEXT NOT NULL,
                                        original TEXT NOT NULL, novo TEXT NOT NULL, desfeito_em TEXT);
CREATE TABLE IF NOT EXISTS assistidas (id INTEGER PRIMARY KEY AUTOINCREMENT, data TEXT NOT NULL, serie TEXT NOT NULL,
                                       temporada INTEGER, episodio INTEGER, arquivo TEXT, destino TEXT);
CREATE TABLE IF NOT EXISTS legendas_estado (chave TEXT PRIMARY KEY, valor TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS backups_texto (id INTEGER PRIMARY KEY AUTOINCREMENT, data TEXT NOT NULL,
                                          tabela TEXT NOT NULL, texto TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS series_info (chave TEXT PRIMARY KEY, serie TEXT NOT NULL,
                                        status TEXT NOT NULL DEFAULT 'acompanhando', nota INTEGER,
                                        obs TEXT NOT NULL DEFAULT '');
CREATE TABLE IF NOT EXISTS calendario (chave TEXT PRIMARY KEY, serie TEXT NOT NULL, tmdb INTEGER, situacao TEXT,
                                       ult_data TEXT, ult_t INTEGER, ult_e INTEGER,
                                       prox_data TEXT, prox_t INTEGER, prox_e INTEGER, atualizado_em TEXT);
CREATE TABLE IF NOT EXISTS legenda_auto (chave TEXT PRIMARY KEY, serie TEXT NOT NULL, temporada INTEGER, episodio INTEGER,
                                         tentativas INTEGER NOT NULL DEFAULT 0, ultima TEXT, resultado TEXT);
CREATE TABLE IF NOT EXISTS jf_series (chave TEXT PRIMARY KEY, serie TEXT NOT NULL, jf_id TEXT, favorita INTEGER NOT NULL DEFAULT 0,
                                      situacao TEXT, ano INTEGER, nota REAL, generos TEXT, poster_tag TEXT, atualizado_em TEXT);
CREATE TABLE IF NOT EXISTS jf_episodios (chave TEXT PRIMARY KEY, serie TEXT NOT NULL, temporada INTEGER, episodio INTEGER,
                                         jf_id TEXT, visto INTEGER NOT NULL DEFAULT 0, plays INTEGER NOT NULL DEFAULT 0,
                                         ultima_reproducao TEXT, posicao_seg INTEGER NOT NULL DEFAULT 0, duracao_seg INTEGER NOT NULL DEFAULT 0,
                                         estreia TEXT, legendas TEXT, arquivo TEXT);
CREATE TABLE IF NOT EXISTS jf_proximos (chave TEXT PRIMARY KEY, serie TEXT NOT NULL, temporada INTEGER, episodio INTEGER, estreia TEXT);
CREATE TABLE IF NOT EXISTS avisos (chave TEXT PRIMARY KEY, canal TEXT, enviado_em TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS streaming (chave TEXT PRIMARY KEY, serie TEXT NOT NULL, tmdb INTEGER, pais TEXT,
                                      provedores TEXT, atualizado_em TEXT);
CREATE TABLE IF NOT EXISTS trakt_enviados (chave TEXT PRIMARY KEY, enviado_em TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS ix_assistidas_serie ON assistidas (serie);
CREATE INDEX IF NOT EXISTS ix_renomeacoes_desfeito ON renomeacoes (desfeito_em);
"""

_LINHA_ATIVA = re.compile(r'^\s*([^#=][^=]*?)\s*=\s*(.+?)\s*$')
_LINHA_COMENTADA = re.compile(r'^\s*#\s*([^#=][^=]*?)\s*=\s*(.+?)\s*$')


def agora():
    return datetime.now().strftime('%Y-%m-%dT%H:%M:%S')


def caminho_banco(pasta_cfg):
    return os.path.join(pasta_cfg, NOME_BANCO)


@contextmanager
def conexao(banco):
    """Abre, entrega, confirma (commit) e fecha. Uma conexao por chamada: seguro entre threads."""
    os.makedirs(os.path.dirname(os.path.abspath(banco)), exist_ok=True)
    c = sqlite3.connect(banco, timeout=15)
    c.row_factory = sqlite3.Row
    try:
        c.execute('PRAGMA foreign_keys = ON')
        yield c
        c.commit()
    except BaseException:
        c.rollback()
        raise
    finally:
        c.close()


# ------------------------------------------------------------------ inicio e migracao
_PRONTOS = set()          # bancos ja preparados neste processo (evita refazer a cada consulta)
resumo_importacao = None  # preenchido na primeira importacao; a tela mostra e limpa


def iniciar(banco, pasta_cfg):
    """Cria as tabelas e, uma unica vez, importa os arquivos antigos. Seguro chamar sempre."""
    global resumo_importacao
    chave = os.path.normcase(os.path.abspath(banco))
    if chave in _PRONTOS and os.path.exists(banco):
        return None
    with conexao(banco) as c:
        c.executescript(ESQUEMA)
        pronto = c.execute("SELECT 1 FROM meta WHERE chave='migrado_arquivos'").fetchone()
        for linha in CAB_CFG:                                        # padroes da configuracao (nao sobrescreve)
            m = _LINHA_ATIVA.match(linha)
            if m:
                c.execute('INSERT OR IGNORE INTO config (chave, valor) VALUES (?, ?)', (m.group(1).lower(), m.group(2)))
        if pronto:
            _PRONTOS.add(chave)
            return None
        resumo, movidos = _importar_arquivos(c, pasta_cfg)
        c.execute("INSERT OR REPLACE INTO meta VALUES ('migrado_arquivos', ?)", (agora(),))
        c.execute("INSERT OR REPLACE INTO meta VALUES ('migracao_resumo', ?)", (json.dumps(resumo, ensure_ascii=False),))
    _mover_originais(pasta_cfg, movidos)                             # so depois do commit
    _PRONTOS.add(chave)
    resumo_importacao = resumo
    return resumo


def _ler_texto(caminho):
    with open(caminho, encoding='utf-8-sig') as f:
        return f.read()


def _importar_arquivos(c, pasta_cfg):
    resumo, movidos = {}, []

    def existe(nome):
        p = os.path.join(pasta_cfg, nome)
        return p if os.path.isfile(p) else None

    p = existe('padronizar_config.txt')
    if p:
        n = 0
        for linha in _ler_texto(p).splitlines():
            m = _LINHA_ATIVA.match(linha)
            if m:
                c.execute('INSERT OR REPLACE INTO config (chave, valor) VALUES (?, ?)', (m.group(1).lower(), m.group(2)))
                n += 1
        resumo['config'] = n
        movidos.append(p)
    for arquivo, tabela in ARQUIVO_PARA_TABELA.items():
        p = existe(arquivo)
        if p:
            resumo[tabela] = _gravar_linhas(c, tabela, _ler_texto(p), guardar_backup=False)
            movidos.append(p)
    for nome in sorted(os.listdir(pasta_cfg)) if os.path.isdir(pasta_cfg) else []:
        baixo = nome.lower()
        caminho = os.path.join(pasta_cfg, nome)
        if baixo == 'renomeacao_log.csv' or re.fullmatch(r'renomeacao_log_desfeito_\d{8}_\d{6}\.csv', baixo):
            desfeito = None
            m = re.search(r'_(\d{4})(\d{2})(\d{2})_(\d{2})(\d{2})(\d{2})\.csv$', baixo)
            if m:
                desfeito = '{}-{}-{}T{}:{}:{}'.format(*m.groups())
            elif baixo != 'renomeacao_log.csv':
                desfeito = agora()
            n = 0
            with open(caminho, newline='', encoding='utf-8-sig') as f:
                for r in csv.DictReader(f):
                    if r.get('Original') and r.get('Novo'):
                        c.execute('INSERT INTO renomeacoes (data, original, novo, desfeito_em) VALUES (?,?,?,?)',
                                  (r.get('Data') or '', r['Original'], r['Novo'], desfeito))
                        n += 1
            resumo[nome] = n
            movidos.append(caminho)
    p = existe('assistidas_log.csv')
    if p:
        n = 0
        with open(p, newline='', encoding='utf-8-sig') as f:
            for r in csv.DictReader(f):
                try:
                    t, e = int(r.get('Temporada')), int(r.get('Episodio'))
                except (TypeError, ValueError):
                    t = e = None
                c.execute('INSERT INTO assistidas (data, serie, temporada, episodio, arquivo, destino) VALUES (?,?,?,?,?,?)',
                          (r.get('Data') or '', r.get('Serie') or '', t, e, r.get('Arquivo'), r.get('Destino')))
                n += 1
        resumo['assistidas'] = n
        movidos.append(p)
    p = existe('legendas_estado.json')
    if p:
        with open(p, encoding='utf-8') as f:
            est = json.load(f)
        for k, v in est.items():
            c.execute('INSERT OR REPLACE INTO legendas_estado (chave, valor) VALUES (?, ?)',
                      (k, json.dumps(v, ensure_ascii=False)))
        resumo['legendas_estado'] = len(est)
        movidos.append(p)
    return resumo, movidos


def _mover_originais(pasta_cfg, arquivos):
    if not arquivos:
        return
    destino = os.path.join(pasta_cfg, 'backups', f'pre_banco_{datetime.now():%Y%m%d_%H%M%S}')
    os.makedirs(destino, exist_ok=True)
    for a in arquivos:
        try:
            shutil.move(a, os.path.join(destino, os.path.basename(a)))
        except OSError:
            pass


# ------------------------------------------------------------------ tabelas chave = valor
def ler_dict(banco, tabela):
    """{chave em minusculas: valor} das linhas ativas (igual ao antigo ler_config)."""
    with conexao(banco) as c:
        if tabela == 'config':
            return {r['chave']: r['valor'] for r in c.execute('SELECT chave, valor FROM config')}
        return {r['chave']: r['valor'] for r in c.execute(f'SELECT chave, valor FROM {tabela} WHERE ativo = 1')}


def chaves_conhecidas(banco, tabela):
    """Todas as chaves da tabela, ativas ou comentadas (para nao repetir serie ja listada)."""
    with conexao(banco) as c:
        return {r['chave'] for r in c.execute(f'SELECT chave FROM {tabela}')}


def acrescentar_comentadas(banco, tabela, nomes):
    """Insere como comentadas as series que ainda nao estao na tabela. Devolve as inseridas (ordenadas)."""
    padrao = TABELAS[tabela][2]
    with conexao(banco) as c:
        conhecidas = {r['chave'] for r in c.execute(f'SELECT chave FROM {tabela}')}
        novas = sorted({n for n in nomes if n.lower() not in conhecidas}, key=str.lower)
        for n in novas:
            c.execute(f'INSERT INTO {tabela} (chave, serie, valor, ativo) VALUES (?, ?, ?, 0)', (n.lower(), n, padrao))
    return novas


def texto(banco, tabela):
    """Texto para o editor da tela: cabecalho + 'Serie = valor' (ativas primeiro; comentadas com #)."""
    cab, aceita_comentada, _ = TABELAS[tabela]
    with conexao(banco) as c:
        linhas = list(cab)
        ativas = c.execute(f'SELECT serie, valor FROM {tabela} WHERE ativo = 1 ORDER BY serie COLLATE NOCASE').fetchall()
        lixo = c.execute(f'SELECT serie, valor FROM {tabela} WHERE ativo = 0 ORDER BY serie COLLATE NOCASE').fetchall()
    linhas += [f"{r['serie']} = {r['valor']}" for r in ativas]
    if lixo:
        linhas.append('')
        linhas += [f"# {r['serie']} = {r['valor']}" for r in lixo]
    return '\n'.join(linhas) + '\n'


def _backup_tabela(c, tabela):
    """Guarda em backups_texto o conteudo atual da tabela (formato 'Serie = valor'; comentadas com #)."""
    antes = c.execute(f'SELECT serie, valor, ativo FROM {tabela} ORDER BY serie COLLATE NOCASE').fetchall()
    if antes:
        ant = '\n'.join(('' if r['ativo'] else '# ') + f"{r['serie']} = {r['valor']}" for r in antes)
        c.execute('INSERT INTO backups_texto (data, tabela, texto) VALUES (?, ?, ?)', (agora(), tabela, ant))


def backup_tabela(banco, tabela):
    with conexao(banco) as c:
        _backup_tabela(c, tabela)


def _gravar_linhas(c, tabela, conteudo, guardar_backup=True):
    """Substitui o conteudo da tabela pelo texto (formato 'Serie = valor'). Devolve quantas linhas ativas."""
    cab, aceita_comentada, _ = TABELAS[tabela]
    if guardar_backup:
        _backup_tabela(c, tabela)
    linhas, vistos = [], set()
    for linha in conteudo.splitlines():
        if not linha.strip():
            continue
        m = _LINHA_ATIVA.match(linha)
        ativo = 1
        if not m and aceita_comentada:
            m = _LINHA_COMENTADA.match(linha)
            ativo = 0
            if m and ':' in m.group(1):                  # linha de cabecalho ("Formato: ... = ...")
                m = None
        if not m:
            continue
        valor = m.group(2)
        if tabela == 'ultimos_vistos':                   # guarda so o SxxEyy (sem o comentario do arquivo antigo)
            mv = re.search(r'[sS](\d{1,2})[eE](\d{1,3})', valor)
            if mv:
                valor = f'S{int(mv.group(1)):02d}E{int(mv.group(2)):02d}'
        chave = m.group(1).lower()
        if chave in vistos:                              # repetida: vale a ultima ativa
            linhas = [x for x in linhas if x[0] != chave]
        vistos.add(chave)
        linhas.append((chave, m.group(1), valor, ativo))
    c.execute(f'DELETE FROM {tabela}')
    c.executemany(f'INSERT INTO {tabela} (chave, serie, valor, ativo) VALUES (?, ?, ?, ?)', linhas)
    return sum(1 for x in linhas if x[3])


def salvar_texto(banco, tabela, conteudo):
    """Grava o texto do editor na tabela; o conteudo anterior fica em backups_texto."""
    with conexao(banco) as c:
        return _gravar_linhas(c, tabela, conteudo)


# ------------------------------------------------------------------ renomeacoes (log / desfazer)
def registrar_renomeacao(banco, original, novo):
    with conexao(banco) as c:
        return c.execute('INSERT INTO renomeacoes (data, original, novo) VALUES (?, ?, ?)',
                         (agora(), original, novo)).lastrowid


def apagar_renomeacao(banco, rid):
    with conexao(banco) as c:
        c.execute('DELETE FROM renomeacoes WHERE id = ?', (rid,))


def renomeacoes_pendentes(banco, limite=None):
    """Linhas ainda nao desfeitas, da mais recente para a mais antiga: dicts Data/Original/Novo/id."""
    sql = 'SELECT id, data, original, novo FROM renomeacoes WHERE desfeito_em IS NULL ORDER BY id DESC'
    if limite:
        sql += f' LIMIT {int(limite)}'
    with conexao(banco) as c:
        return [{'id': r['id'], 'Data': r['data'], 'Original': r['original'], 'Novo': r['novo']} for r in c.execute(sql)]


def marcar_desfeitas(banco, ids):
    with conexao(banco) as c:
        c.executemany('UPDATE renomeacoes SET desfeito_em = ? WHERE id = ?', [(agora(), i) for i in ids])


# ------------------------------------------------------------------ assistidas
def registrar_assistidas(banco, serie, temporada, episodio, itens, data=None):
    """itens = [(arquivo_relativo, destino)]. data = quando o episodio foi visto de verdade (padrao: agora)."""
    quando = data or agora()
    with conexao(banco) as c:
        c.executemany('INSERT INTO assistidas (data, serie, temporada, episodio, arquivo, destino) VALUES (?,?,?,?,?,?)',
                      [(quando, serie, temporada, episodio, a, d) for a, d in itens])


def assistidas(banco):
    """[(serie, temporada, episodio)] de tudo que ja foi marcado como assistido."""
    with conexao(banco) as c:
        return [(r['serie'], r['temporada'], r['episodio']) for r in
                c.execute('SELECT serie, temporada, episodio FROM assistidas WHERE temporada IS NOT NULL')]


# ------------------------------------------------------------------ estado da aba Legendas
def ler_estado(banco):
    with conexao(banco) as c:
        est = {}
        for r in c.execute('SELECT chave, valor FROM legendas_estado'):
            try:
                est[r['chave']] = json.loads(r['valor'])
            except ValueError:
                pass
        return est


def gravar_estado(banco, est):
    with conexao(banco) as c:
        c.executemany('INSERT OR REPLACE INTO legendas_estado (chave, valor) VALUES (?, ?)',
                      [(k, json.dumps(v, ensure_ascii=False)) for k, v in est.items()])


# ------------------------------------------------------------------ manutencao (telas)
def listar(banco, tabela):
    """[dict(chave, serie, valor, ativo)] ordenado por serie."""
    with conexao(banco) as c:
        return [dict(r) for r in c.execute(
            f'SELECT chave, serie, valor, ativo FROM {tabela} ORDER BY serie COLLATE NOCASE')]


def salvar_linha(banco, tabela, serie, valor, ativo=1, chave_antiga=None):
    """Insere ou atualiza uma linha (a chave e a serie em minusculas). Se o nome mudou, apaga a chave antiga."""
    serie, valor = serie.strip(), valor.strip()
    if not serie or not valor:
        raise ValueError('Preencha o nome e o valor.')
    with conexao(banco) as c:
        if chave_antiga and chave_antiga != serie.lower():
            c.execute(f'DELETE FROM {tabela} WHERE chave = ?', (chave_antiga,))
        c.execute(f'INSERT OR REPLACE INTO {tabela} (chave, serie, valor, ativo) VALUES (?, ?, ?, ?)',
                  (serie.lower(), serie, valor, 1 if ativo else 0))


def excluir_linha(banco, tabela, chave):
    with conexao(banco) as c:
        c.execute(f'DELETE FROM {tabela} WHERE chave = ?', (chave,))


def gravar_config(banco, chave, valor):
    with conexao(banco) as c:
        c.execute('INSERT OR REPLACE INTO config (chave, valor) VALUES (?, ?)', (chave.lower(), str(valor)))


def listar_assistidas(banco, filtro='', limite=1000):
    """Linhas de assistidas (mais recentes primeiro), filtradas pelo nome da serie."""
    with conexao(banco) as c:
        return [dict(r) for r in c.execute(
            'SELECT id, data, serie, temporada, episodio, arquivo, destino FROM assistidas '
            'WHERE serie LIKE ? ORDER BY id DESC LIMIT ?', (f'%{filtro.strip()}%', int(limite)))]


def excluir_assistidas(banco, ids):
    with conexao(banco) as c:
        c.executemany('DELETE FROM assistidas WHERE id = ?', [(i,) for i in ids])


def resumo_assistidas(banco):
    """[(serie, episodios distintos, ultima temporada, ultimo episodio)]"""
    with conexao(banco) as c:
        return [(r['serie'], r['n'], r['t'], r['e']) for r in c.execute(
            'SELECT MIN(serie) AS serie, COUNT(DISTINCT temporada * 1000 + episodio) AS n, '
            'MAX(temporada * 1000 + episodio) / 1000 AS t, MAX(temporada * 1000 + episodio) % 1000 AS e '
            'FROM assistidas WHERE temporada IS NOT NULL GROUP BY lower(serie) ORDER BY lower(serie)')]


def listar_backups(banco, limite=200):
    with conexao(banco) as c:
        return [dict(r) for r in c.execute(
            'SELECT id, data, tabela, LENGTH(texto) AS tamanho FROM backups_texto ORDER BY id DESC LIMIT ?', (int(limite),))]


def restaurar_backup(banco, bid):
    """Volta a tabela ao texto guardado (o estado atual tambem vira backup). Devolve o nome da tabela."""
    with conexao(banco) as c:
        r = c.execute('SELECT tabela, texto FROM backups_texto WHERE id = ?', (bid,)).fetchone()
        if not r:
            raise ValueError('Backup nao encontrado.')
        _gravar_linhas(c, r['tabela'], r['texto'])
        return r['tabela']


def texto_backup(banco, bid):
    with conexao(banco) as c:
        r = c.execute('SELECT texto FROM backups_texto WHERE id = ?', (bid,)).fetchone()
        return r['texto'] if r else ''


def copiar_banco(banco, destino):
    """Copia consistente do banco (API de backup do SQLite) para o arquivo `destino`."""
    os.makedirs(os.path.dirname(os.path.abspath(destino)), exist_ok=True)
    origem = sqlite3.connect(banco, timeout=15)
    try:
        dest = sqlite3.connect(destino)
        try:
            origem.backup(dest)
        finally:
            dest.close()
    finally:
        origem.close()


def compactar(banco):
    c = sqlite3.connect(banco, timeout=15)
    try:
        c.execute('VACUUM')
    finally:
        c.close()


# ------------------------------------------------------------------ avisos (Telegram), streaming, Trakt, meta
def meta_ler(banco, chave):
    with conexao(banco) as c:
        r = c.execute('SELECT valor FROM meta WHERE chave = ?', (chave,)).fetchone()
    return r['valor'] if r else ''


def meta_gravar(banco, chave, valor):
    with conexao(banco) as c:
        c.execute('INSERT OR REPLACE INTO meta VALUES (?, ?)', (chave, str(valor)))


def avisos_enviados(banco):
    with conexao(banco) as c:
        return {r['chave'] for r in c.execute('SELECT chave FROM avisos')}


def marcar_avisos(banco, chaves, canal='telegram'):
    with conexao(banco) as c:
        c.executemany('INSERT OR REPLACE INTO avisos (chave, canal, enviado_em) VALUES (?,?,?)', [(k, canal, agora()) for k in chaves])


def limpar_avisos_antigos(banco, dias=120):
    corte = (datetime.now() - timedelta(days=dias)).strftime('%Y-%m-%dT%H:%M:%S')
    with conexao(banco) as c:
        c.execute('DELETE FROM avisos WHERE enviado_em < ?', (corte,))


def ler_streaming(banco):
    """{serie em minusculas: {chave, serie, tmdb, pais, provedores (texto "A, B"), atualizado_em}}"""
    with conexao(banco) as c:
        return {r['chave']: dict(r) for r in c.execute('SELECT * FROM streaming')}


def gravar_streaming(banco, serie, tmdb, pais, provedores):
    with conexao(banco) as c:
        c.execute('INSERT OR REPLACE INTO streaming (chave, serie, tmdb, pais, provedores, atualizado_em) VALUES (?,?,?,?,?,?)',
                  (serie.lower(), serie, tmdb, pais, ', '.join(provedores), agora()))


def trakt_enviados(banco):
    with conexao(banco) as c:
        return {r['chave'] for r in c.execute('SELECT chave FROM trakt_enviados')}


def marcar_trakt(banco, chaves):
    with conexao(banco) as c:
        c.executemany('INSERT OR REPLACE INTO trakt_enviados (chave, enviado_em) VALUES (?,?)', [(k, agora()) for k in chaves])


def info_banco(banco):
    """dict: tamanho (bytes), linhas por tabela, resumo da migracao."""
    with conexao(banco) as c:
        n = {t: c.execute(f'SELECT COUNT(*) FROM {t}').fetchone()[0] for t in
             ('config', 'grupos', 'excecoes', 'ultimos_vistos', 'renomeacoes', 'assistidas', 'legendas_estado', 'backups_texto',
              'series_info', 'calendario', 'legenda_auto', 'jf_series', 'jf_episodios', 'avisos', 'streaming')}
        m = c.execute("SELECT valor FROM meta WHERE chave = 'migrado_arquivos'").fetchone()
    return {'tamanho': os.path.getsize(banco) if os.path.exists(banco) else 0, 'linhas': n, 'migrado_em': m['valor'] if m else ''}


# ------------------------------------------------------------------ status/nota/observacao por serie
STATUS_SERIE = ('acompanhando', 'pausada', 'abandonada', 'finalizada')


def ler_series_info(banco):
    """{chave em minusculas: dict(serie, status, nota, obs)}"""
    with conexao(banco) as c:
        return {r['chave']: dict(r) for r in c.execute('SELECT chave, serie, status, nota, obs FROM series_info')}


def salvar_series_info(banco, serie, status='acompanhando', nota=None, obs=''):
    if status not in STATUS_SERIE:
        raise ValueError('Status invalido.')
    nota = int(nota) if nota not in (None, '', 0, '0') else None
    if nota is not None and not 1 <= nota <= 10:
        raise ValueError('A nota vai de 1 a 10.')
    with conexao(banco) as c:
        c.execute('INSERT OR REPLACE INTO series_info (chave, serie, status, nota, obs) VALUES (?, ?, ?, ?, ?)',
                  (serie.strip().lower(), serie.strip(), status, nota, (obs or '').strip()))


# ------------------------------------------------------------------ calendario de lancamentos (TMDB)
def ler_calendario(banco):
    with conexao(banco) as c:
        return {r['chave']: dict(r) for r in c.execute('SELECT * FROM calendario')}


def gravar_calendario(banco, serie, tmdb, situacao, ult, prox):
    """ult / prox = dict(data, t, e) ou None."""
    ult, prox = ult or {}, prox or {}
    with conexao(banco) as c:
        c.execute('INSERT OR REPLACE INTO calendario (chave, serie, tmdb, situacao, ult_data, ult_t, ult_e, '
                  'prox_data, prox_t, prox_e, atualizado_em) VALUES (?,?,?,?,?,?,?,?,?,?,?)',
                  (serie.lower(), serie, tmdb, situacao or '', ult.get('data') or '', ult.get('t'), ult.get('e'),
                   prox.get('data') or '', prox.get('t'), prox.get('e'), agora()))


# ------------------------------------------------------------------ busca automatica de legendas
def ler_legenda_auto(banco):
    with conexao(banco) as c:
        return {r['chave']: dict(r) for r in c.execute('SELECT * FROM legenda_auto')}


def gravar_legenda_auto(banco, serie, temporada, episodio, resultado):
    chave = f'{serie.lower()}|{int(temporada)}|{int(episodio)}'
    with conexao(banco) as c:
        r = c.execute('SELECT tentativas FROM legenda_auto WHERE chave = ?', (chave,)).fetchone()
        c.execute('INSERT OR REPLACE INTO legenda_auto (chave, serie, temporada, episodio, tentativas, ultima, resultado) '
                  'VALUES (?,?,?,?,?,?,?)', (chave, serie, temporada, episodio, (r['tentativas'] if r else 0) + 1, agora(), resultado))


# ------------------------------------------------------------------ copia local do que o Jellyfin sabe (cache; nao entra no "Importar")
def gravar_jf(banco, series, episodios, proximos):
    """Troca o cache inteiro. series/episodios/proximos = listas de dict (ver padronizar_extras.jellyfin_snapshot)."""
    with conexao(banco) as c:
        c.execute('DELETE FROM jf_series')
        c.execute('DELETE FROM jf_episodios')
        c.execute('DELETE FROM jf_proximos')
        c.executemany('INSERT OR REPLACE INTO jf_series VALUES (?,?,?,?,?,?,?,?,?,?)',
                      [(s['serie'].lower(), s['serie'], s.get('id'), 1 if s.get('favorita') else 0, s.get('situacao') or '',
                        s.get('ano'), s.get('nota'), s.get('generos') or '', s.get('poster_tag') or '', agora()) for s in series])
        c.executemany('INSERT OR REPLACE INTO jf_episodios VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)',
                      [(f"{e['serie'].lower()}|{e['temporada']}|{e['episodio']}", e['serie'], e['temporada'], e['episodio'], e.get('id'),
                        1 if e.get('visto') else 0, e.get('plays') or 0, e.get('ultima') or '', e.get('posicao') or 0,
                        e.get('duracao') or 0, e.get('estreia') or '', e.get('legendas') or '', e.get('arquivo') or '') for e in episodios])
        c.executemany('INSERT OR REPLACE INTO jf_proximos VALUES (?,?,?,?,?)',
                      [(f"{p['serie'].lower()}|{p['temporada']}|{p['episodio']}", p['serie'], p['temporada'], p['episodio'],
                        p.get('estreia') or '') for p in proximos])
        c.execute("INSERT OR REPLACE INTO meta VALUES ('jf_atualizado', ?)", (agora(),))


def jf_atualizado_em(banco):
    with conexao(banco) as c:
        r = c.execute("SELECT valor FROM meta WHERE chave = 'jf_atualizado'").fetchone()
    return r['valor'] if r else ''


def ler_jf_series(banco):
    with conexao(banco) as c:
        return {r['chave']: dict(r) for r in c.execute('SELECT * FROM jf_series')}


def ler_jf_episodios(banco):
    with conexao(banco) as c:
        return {r['chave']: dict(r) for r in c.execute('SELECT * FROM jf_episodios')}


def ler_jf_proximos(banco):
    with conexao(banco) as c:
        return [dict(r) for r in c.execute('SELECT * FROM jf_proximos ORDER BY estreia, serie')]


def corrigir_datas_assistidas(banco, datas):
    """datas = {(serie em minusculas, temporada, episodio): 'AAAA-MM-DDTHH:MM:SS' real}. So troca quando a data gravada e POSTERIOR
    a real (a gravada e a do dia em que o episodio foi marcado aqui). Devolve quantas linhas mudaram."""
    n = 0
    with conexao(banco) as c:
        for (serie, t, e), real in datas.items():
            n += c.execute('UPDATE assistidas SET data = ? WHERE lower(serie) = ? AND temporada = ? AND episodio = ? AND data > ?',
                           (real, serie, t, e, real)).rowcount
    return n


# ------------------------------------------------------------------ estatisticas
def episodios_assistidos(banco):
    """[(serie, temporada, episodio, data da primeira marcacao)] - um por episodio (video e legenda contam uma vez)."""
    with conexao(banco) as c:
        return [(r['serie'], r['temporada'], r['episodio'], r['d']) for r in c.execute(
            'SELECT MIN(serie) AS serie, temporada, episodio, MIN(data) AS d FROM assistidas WHERE temporada IS NOT NULL '
            'GROUP BY lower(serie), temporada, episodio')]      # "NCIS New York" e "Ncis New York" sao a mesma serie


# ------------------------------------------------------------------ juntar dados de outro banco (casa <-> trabalho)
def _se(valor):
    m = re.search(r'[sS](\d{1,2})[eE](\d{1,3})', valor or '')
    return (int(m.group(1)), int(m.group(2))) if m else (0, 0)


def _limpa_se(valor):
    """'S05E06   (comentario)' -> 'S05E06'."""
    m = re.search(r'[sS](\d{1,2})[eE](\d{1,3})', valor or '')
    return f'S{int(m.group(1)):02d}E{int(m.group(2)):02d}' if m else valor


def importar_banco(banco, origem):
    """Junta os dados de outro padronizar.db (ex.: o de casa) ao banco atual, SEM apagar nada do atual.
    Antes grava uma copia do banco atual em backups\\antes_importar_<data>.db. Devolve {assunto: quantidade}.
    Regras: grupos/excecoes/series_info = entram so as que faltam (grupo pendente vira ativo se o outro tiver);
    ultimos_vistos = fica o episodio mais adiante; assistidas = entram as que faltam; legendas_estado = so as novas;
    calendario = o mais recente. Nao entram: config, renomeacoes (referem-se aos arquivos do outro PC), backups_texto
    e legenda_auto."""
    if os.path.abspath(origem) == os.path.abspath(banco):
        raise ValueError('O arquivo escolhido e o proprio banco atual.')
    if not os.path.isfile(origem):
        raise ValueError('Arquivo nao encontrado.')
    try:
        t = sqlite3.connect(origem)
        try:
            tabelas = {r[0] for r in t.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
        finally:
            t.close()
    except sqlite3.DatabaseError:
        raise ValueError('O arquivo escolhido nao e um banco SQLite.')
    if not {'grupos', 'assistidas'} <= tabelas:
        raise ValueError('O arquivo escolhido nao parece ser um banco do Padronizar series.')
    copiar_banco(banco, os.path.join(os.path.dirname(os.path.abspath(banco)), 'backups',
                                     f'antes_importar_{datetime.now():%Y%m%d_%H%M%S}.db'))
    res = {}
    c = sqlite3.connect(banco, timeout=15)
    c.row_factory = sqlite3.Row
    try:
        c.execute('ATTACH DATABASE ? AS o', (origem,))
        c.execute('BEGIN')

        def tem(nome):
            return nome in tabelas

        if tem('grupos'):
            n = c.execute('INSERT INTO grupos (chave, serie, valor, ativo) SELECT chave, serie, valor, ativo FROM o.grupos '
                          'WHERE chave NOT IN (SELECT chave FROM main.grupos)').rowcount
            n += c.execute('UPDATE main.grupos SET valor = (SELECT x.valor FROM o.grupos x WHERE x.chave = main.grupos.chave), '
                           'ativo = 1 WHERE ativo = 0 AND EXISTS (SELECT 1 FROM o.grupos x WHERE x.chave = main.grupos.chave '
                           'AND x.ativo = 1)').rowcount
            res['grupos'] = n
        if tem('excecoes'):
            res['excecoes'] = c.execute('INSERT INTO excecoes (chave, serie, valor, ativo) SELECT chave, serie, valor, ativo '
                                        'FROM o.excecoes WHERE chave NOT IN (SELECT chave FROM main.excecoes)').rowcount
        if tem('ultimos_vistos'):
            n = 0
            locais = {r['chave']: r for r in c.execute('SELECT chave, valor, ativo FROM main.ultimos_vistos')}
            for r in c.execute('SELECT chave, serie, valor, ativo FROM o.ultimos_vistos').fetchall():
                loc = locais.get(r['chave'])
                if loc is None:
                    c.execute('INSERT INTO ultimos_vistos (chave, serie, valor, ativo) VALUES (?,?,?,?)',
                              (r['chave'], r['serie'], _limpa_se(r['valor']), r['ativo']))
                    n += 1
                elif r['ativo'] and (not loc['ativo'] or _se(r['valor']) > _se(loc['valor'])):
                    c.execute('UPDATE ultimos_vistos SET valor = ?, ativo = 1 WHERE chave = ?', (_limpa_se(r['valor']), r['chave']))
                    n += 1
            res['ultimos_vistos'] = n
        if tem('assistidas'):
            res['assistidas'] = c.execute(
                'INSERT INTO assistidas (data, serie, temporada, episodio, arquivo, destino) '
                'SELECT data, serie, temporada, episodio, arquivo, destino FROM o.assistidas x WHERE NOT EXISTS ('
                'SELECT 1 FROM main.assistidas m WHERE m.data = x.data AND m.serie = x.serie AND m.temporada IS x.temporada '
                'AND m.episodio IS x.episodio AND m.arquivo IS x.arquivo)').rowcount
        if tem('legendas_estado'):
            res['legendas_estado'] = c.execute('INSERT OR IGNORE INTO legendas_estado (chave, valor) '
                                               'SELECT chave, valor FROM o.legendas_estado').rowcount
        if tem('series_info'):
            res['series_info'] = c.execute('INSERT OR IGNORE INTO series_info (chave, serie, status, nota, obs) '
                                           'SELECT chave, serie, status, nota, obs FROM o.series_info').rowcount
        if tem('calendario'):
            res['calendario'] = c.execute(
                'INSERT OR REPLACE INTO calendario (chave, serie, tmdb, situacao, ult_data, ult_t, ult_e, prox_data, prox_t, '
                'prox_e, atualizado_em) SELECT chave, serie, tmdb, situacao, ult_data, ult_t, ult_e, prox_data, prox_t, prox_e, '
                'atualizado_em FROM o.calendario x WHERE NOT EXISTS (SELECT 1 FROM main.calendario m WHERE m.chave = x.chave '
                'AND COALESCE(m.atualizado_em, \'\') >= COALESCE(x.atualizado_em, \'\'))').rowcount
        c.commit()
    except BaseException:
        c.rollback()
        raise
    finally:
        c.close()                                              # fechar tambem solta o banco de origem
    return res
