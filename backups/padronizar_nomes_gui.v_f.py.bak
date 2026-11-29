#!/usr/bin/env python3
"""Padronizador de series (GUI).

Renomeia para "Nome da Serie SxxEyy.ext" e move para a pasta do grupo (Eu / Eu e Esposa).
Aba "Para assistir": cartoes com serie, temporada e episodio; ao marcar "Assistida" o video e a legenda
sao removidos (Lixeira) e a lista e atualizada (registro em assistidas_log.csv).
Le a pasta a cada atualizacao, entao arquivos novos sao detectados sozinhos.

Configuracao fora do codigo (na mesma pasta do script, ou na pasta escolhida):
  padronizar_grupos.txt    -> Serie = Grupo
  padronizar_excecoes.txt  -> chave em minusculas = Nome Correto (so se a regra automatica errar)
O log (renomeacao_log.csv) tem o mesmo formato do script PowerShell, entao o desfazer funciona nos dois.
Somente biblioteca padrao (tkinter).
"""
import csv
import json
import os
import re
import shutil
import sys
import queue
import threading
import time
import traceback
from datetime import datetime, timedelta

try:
    import legendas_serie
except ImportError:
    legendas_serie = None

try:
    import tkinter as tk
    from tkinter import filedialog, messagebox, ttk
except ImportError:  # permite importar a logica sem interface (testes)
    tk = None

VERSAO = '2026.11.29-f (periodo sem falso positivo)'   # aparece no titulo da janela: confira para saber o que esta rodando
EXTENSOES = {'.mkv', '.mp4', '.avi', '.srt', '.ass', '.sub', '.idx'}
MINUSCULAS = {'a', 'an', 'and', 'as', 'at', 'but', 'by', 'de', 'do', 'da', 'das', 'dos', 'e',
              'for', 'in', 'of', 'on', 'or', 'the', 'to', 'with'}
PADRAO = re.compile(r'^(.*?)[ ._-]+[sS](\d{1,2})[eE](\d{2,3})(?:[ ._\[(-].*)?$')  # ignora lixo apos o episodio

PARCIAIS = ('.part', '.parts', '.!qb', '.crdownload', '.tmp', '.aria2', '.ut!', '.bc!')
JANELA_PADRAO = 180   # segundos sem alteracao para considerar o arquivo pronto (configuravel)
CAB_CFG = ['# segundos que o video precisa ficar sem alteracao para ser considerado pronto (nao baixando)',
           'segundos_estavel = 180',
           '# idem para legendas (.srt etc.), que sao pequenas e gravadas de uma vez',
           'segundos_estavel_legenda = 10',
           '# sim = <Grupo>\\<Serie>\\episodio (necessario para Jellyfin/Plex agruparem as series); nao = direto no grupo',
           'pasta_por_serie = sim']

CAB_EXC = ['# chave (minusculas, sem pontos) = Nome correto. Linhas com # sao comentarios.',
           '# Use apenas para casos que a regra automatica nao acerta.',
           '# exemplo de formato: nome da serie em minusculas = Nome Correto']
CAB_GRUPOS = ['# Em qual grupo (pasta) cada serie fica. Formato:  Nome da Serie = Grupo',
              '# Serie fora desta lista nao e movida (fica na raiz) e o programa avisa.']


# ------------------------------------------------------------------ logica
PASTA_FERRAMENTAS = '_Organizador'
LEGENDAS = {'.srt', '.ass', '.sub', '.idx'}


def dir_cfg(pasta):
    """Pasta onde ficam configuracoes, log e backups: <pasta>\\_Organizador (se existir) ou a propria pasta."""
    d = os.path.join(pasta, PASTA_FERRAMENTAS)
    return d if os.path.isdir(d) else pasta


def organizar_pasta(pasta):
    """Tira da raiz os arquivos do programa que nao sao series: configuracoes e logs vao para
    _Organizador; backups (.bak) e o script antigo (.ps1) vao para _Organizador\\backups.
    Nada e apagado nem sobrescrito. Devolve a lista de arquivos movidos."""
    destino_cfg = os.path.join(pasta, PASTA_FERRAMENTAS)
    destino_bak = os.path.join(destino_cfg, 'backups')
    movidos = []
    for nome in sorted(os.listdir(pasta)):
        origem = os.path.join(pasta, nome)
        baixo = nome.lower()
        if not os.path.isfile(origem):
            continue
        if re.fullmatch(r'padronizar_(grupos|excecoes|config)\.txt', baixo) or re.fullmatch(r'renomeacao_log.*\.csv', baixo):
            alvo = destino_cfg
        elif baixo.endswith('.bak') or baixo == 'padronizar_nomes.ps1':
            alvo = destino_bak
        else:
            continue
        os.makedirs(alvo, exist_ok=True)
        novo = os.path.join(alvo, nome)
        if os.path.exists(novo):                     # nunca sobrescreve: guarda com carimbo de hora
            base, ext = os.path.splitext(nome)
            novo = os.path.join(alvo, f'{base}_{datetime.now():%Y%m%d_%H%M%S}{ext}')
        try:
            shutil.move(origem, novo)
            movidos.append(nome)
        except OSError:
            pass
    return movidos


def garantir_config(pasta):
    os.makedirs(os.path.join(pasta, PASTA_FERRAMENTAS), exist_ok=True)
    base = dir_cfg(pasta)
    for nome, cab in (('padronizar_excecoes.txt', CAB_EXC), ('padronizar_grupos.txt', CAB_GRUPOS),
                      ('padronizar_config.txt', CAB_CFG)):
        caminho = os.path.join(base, nome)
        if not os.path.exists(caminho):
            with open(caminho, 'w', encoding='utf-8') as f:
                f.write('\n'.join(cab) + '\n')


def ler_config(caminho):
    cfg = {}
    if os.path.exists(caminho):
        with open(caminho, encoding='utf-8-sig') as f:
            for linha in f:
                m = re.match(r'^\s*([^#=][^=]*?)\s*=\s*(.+?)\s*$', linha)
                if m:
                    cfg[m.group(1).lower()] = m.group(2)
    return cfg


def formatar_serie(bruto, excecoes):
    t = re.sub(r'\s+', ' ', re.sub(r'[._]', ' ', bruto)).strip()
    if t.lower() in excecoes:
        return excecoes[t.lower()]
    tok = t.split(' ')
    out, i = [], 0
    while i < len(tok):
        if re.fullmatch(r'[A-Za-z]', tok[i]):          # letras soltas -> sigla com pontos (A.B.C.)
            j, sigla = i, ''
            while j < len(tok) and re.fullmatch(r'[A-Za-z]', tok[j]):
                sigla += tok[j].upper() + '.'
                j += 1
            out.append(sigla if j - i >= 2 else tok[i].upper())
            i = j
            continue
        w = tok[i]
        if i > 0 and w.lower() in MINUSCULAS:
            out.append(w.lower())
        elif re.fullmatch(r'[A-Z]{2,5}', w):           # sigla ja em maiusculas
            out.append(w)
        else:
            out.append(w[:1].upper() + w[1:].lower())
        i += 1
    return ' '.join(out)


def nome_seguro(s):
    return re.sub(r'[<>:"/\\|?*]', '', s).rstrip('. ')


def em_uso(caminho):
    """No Windows, renomear para o mesmo nome falha se outro programa esta com o arquivo aberto."""
    try:
        os.rename(caminho, caminho)
        return False
    except OSError:
        return True


def ler_janela(pasta):
    """(segundos para video, segundos para legenda)"""
    cfg = ler_config(os.path.join(dir_cfg(pasta), 'padronizar_config.txt'))

    def num(chave, padrao):
        try:
            return max(0, int(cfg.get(chave, padrao)))
        except ValueError:
            return padrao
    return num('segundos_estavel', JANELA_PADRAO), num('segundos_estavel_legenda', 10)


def pasta_por_serie(pasta):
    cfg = ler_config(os.path.join(dir_cfg(pasta), 'padronizar_config.txt'))
    return cfg.get('pasta_por_serie', 'sim').strip().lower() not in ('nao', 'n', '0', 'false', 'falso')


def baixando(caminho, janela, tamanho_antes=None):
    """`janela` = (seg video, seg legenda). Motivo pelo qual o arquivo parece ainda estar sendo baixado/gravado; None se estiver pronto."""
    try:
        st = os.stat(caminho)
    except OSError:
        return 'nao encontrado'
    if tamanho_antes is not None and st.st_size != tamanho_antes:
        return 'tamanho mudando'
    seg = janela[1] if os.path.splitext(caminho)[1].lower() in LEGENDAS else janela[0]
    idade = time.time() - st.st_mtime
    # idade negativa = data no futuro (legendas costumam vir com o fuso errado, ex.: +3 h): nao conta como recente
    if 0 <= idade < seg:
        return 'alterado ha pouco'
    stem = os.path.splitext(caminho)[0]
    for suf in PARCIAIS:
        for base in (caminho, stem):
            if os.path.exists(base + suf) or os.path.exists(base + suf.upper()):
                return 'arquivo parcial ao lado'
    if em_uso(caminho):
        return 'em uso por outro programa'
    return None


def escanear(pasta, vistos=None, forcar=False):
    """Le a pasta e devolve (lista de itens, series sem grupo).
    `vistos` (dict nome -> tamanho da leitura anterior) ajuda a notar arquivos que ainda crescem."""
    janela = (0, 0) if forcar else ler_janela(pasta)   # forcar = atualizacao manual: nao espera a janela
    vistos = vistos if vistos is not None else {}
    excecoes = ler_config(os.path.join(dir_cfg(pasta), 'padronizar_excecoes.txt'))
    grupos = ler_config(os.path.join(dir_cfg(pasta), 'padronizar_grupos.txt'))
    itens, sem_grupo = [], set()
    por_serie = pasta_por_serie(pasta)
    # le a raiz e a raiz de cada grupo (assim episodios ja movidos tambem vao para a pasta da serie)
    origens = [''] + sorted({nome_seguro(g) for g in grupos.values() if nome_seguro(g)})
    for reldir in origens:
        pasta_lida = os.path.join(pasta, reldir) if reldir else pasta
        if not os.path.isdir(pasta_lida):
            continue
        for nome in sorted(os.listdir(pasta_lida), key=str.lower):
            caminho = os.path.join(pasta_lida, nome)
            ext = os.path.splitext(nome)[1].lower()
            if not os.path.isfile(caminho) or nome.startswith('.') or ext not in EXTENSOES:
                continue
            m = PADRAO.match(os.path.splitext(nome)[0])
            if not m:
                continue
            serie = formatar_serie(m.group(1), excecoes)
            novo = f'{serie} S{int(m.group(2)):02d}E{int(m.group(3)):02d}{ext}'
            grupo = grupos.get(serie.lower())
            if grupo and not nome_seguro(grupo):      # ex.: "???" deixado sem preencher = sem grupo
                grupo = None
            original = os.path.join(reldir, nome) if reldir else nome
            if grupo:
                partes = [nome_seguro(grupo)] + ([nome_seguro(serie)] if por_serie else []) + [novo]
                rel = os.path.join(*partes)
            else:
                if reldir:                            # ja esta numa pasta de grupo: deixa onde esta
                    continue
                rel = novo
                sem_grupo.add(serie)
            try:
                tamanho = os.path.getsize(caminho)
            except OSError:
                continue
            antes = None if forcar else vistos.get(original)
            vistos[original] = tamanho
            if rel == original:
                continue
            mesma_pasta = os.path.dirname(rel) == os.path.dirname(original)
            destino = os.path.join(pasta, rel)
            if os.path.exists(destino) and not (mesma_pasta and original.lower() == rel.lower() and original != rel):
                status = 'CONFLITO (ja existe)'
            else:
                motivo = baixando(caminho, janela, antes)
                status = f'BAIXANDO ({motivo})' if motivo else 'OK'
            itens.append({'original': original, 'novo': rel, 'status': status})
    return itens, sem_grupo


def aplicar(pasta, itens, forcar=False):
    """Renomeia/move os itens com status OK, gravando o log (backup dos nomes originais)."""
    log = os.path.join(dir_cfg(pasta), 'renomeacao_log.csv')
    novo_log = not os.path.exists(log)
    feitos, erros = 0, []
    janela = (0, 0) if forcar else ler_janela(pasta)
    with open(log, 'a', newline='', encoding='utf-8-sig' if novo_log else 'utf-8') as f:
        w = csv.writer(f, quoting=csv.QUOTE_ALL)
        if novo_log:
            w.writerow(['Data', 'Original', 'Novo'])
        for it in itens:
            if it['status'] != 'OK':
                continue
            origem = os.path.join(pasta, it['original'])
            destino = os.path.join(pasta, it['novo'])
            if baixando(origem, janela):          # confere de novo na hora de mover
                continue
            try:
                w.writerow([datetime.now().strftime('%Y-%m-%dT%H:%M:%S'), it['original'], it['novo']])
                f.flush()
                os.makedirs(os.path.dirname(destino), exist_ok=True)
                if os.path.dirname(it['novo']) == os.path.dirname(it['original']) and it['original'] != it['novo']:   # so troca de maiuscula/minuscula na mesma pasta
                    tmp = destino + '.tmp'
                    os.rename(origem, tmp)
                    os.rename(tmp, destino)
                else:
                    shutil.move(origem, destino)
                feitos += 1
            except OSError as e:
                erros.append(f"{it['original']}: {e}")
    return feitos, erros


def desfazer(pasta):
    log = os.path.join(dir_cfg(pasta), 'renomeacao_log.csv')
    if not os.path.exists(log):
        return 0, ['Nao ha log para desfazer.']
    with open(log, newline='', encoding='utf-8-sig') as f:
        linhas = list(csv.DictReader(f))
    feitos, erros = 0, []
    for l in reversed(linhas):
        atual = os.path.join(pasta, l['Novo'])
        volta = os.path.join(pasta, l['Original'])
        if not os.path.exists(atual):
            continue
        try:
            shutil.move(atual, volta)
            feitos += 1
        except OSError as e:
            erros.append(f"{l['Novo']}: {e}")
    if not erros:
        os.rename(log, log.replace('.csv', f"_desfeito_{datetime.now():%Y%m%d_%H%M%S}.csv"))
    return feitos, erros


def registrar_sem_grupo(pasta, series):
    """Acrescenta ao padronizar_grupos.txt, comentada, cada serie que ainda nao esta la
    (nem comentada). Devolve as que foram adicionadas. Faz backup (.bak) antes de alterar."""
    caminho = os.path.join(dir_cfg(pasta), 'padronizar_grupos.txt')
    with open(caminho, encoding='utf-8-sig') as f:
        texto = f.read()
    conhecidas = {m.group(1).lower() for m in
                  (re.match(r'^\s*#?\s*([^#=][^=]*?)\s*=', l) for l in texto.splitlines()) if m}
    novas = sorted(x for x in series if x.lower() not in conhecidas)
    if not novas:
        return []
    shutil.copy2(caminho, caminho + '.bak')
    with open(caminho, 'a', encoding='utf-8') as f:
        if texto and not texto.endswith('\n'):
            f.write('\n')
        for x in novas:
            f.write(f'# {x} = ???   (serie nova: tire o # e troque ??? pelo grupo)\n')
    return novas


def ler_historico(pasta, limite=300):
    """Ultimos renomeios/movimentos registrados no log (mais recentes primeiro)."""
    log = os.path.join(dir_cfg(pasta), 'renomeacao_log.csv')
    if not os.path.exists(log):
        return []
    try:
        with open(log, newline='', encoding='utf-8-sig') as f:
            linhas = list(csv.DictReader(f))
    except OSError:
        return []
    return list(reversed(linhas))[:limite]


def salvar_com_backup(caminho, texto):
    """Guarda copia do arquivo original (.bak) antes de gravar a alteracao."""
    if os.path.exists(caminho):
        shutil.copy2(caminho, caminho + '.bak')
    with open(caminho, 'w', encoding='utf-8') as f:
        f.write(texto)


# ------------------------------------------------- biblioteca (para assistir)
def listar_biblioteca(pasta):
    """Episodios que ja estao nas pastas dos grupos (Eu / Eu e Esposa...), um item por episodio.
    Cada item: serie, grupo, temporada, episodio, arquivos (video + legendas), baixando (motivo ou None)."""
    cfg = dir_cfg(pasta)
    excecoes = ler_config(os.path.join(cfg, 'padronizar_excecoes.txt'))
    grupos = ler_config(os.path.join(cfg, 'padronizar_grupos.txt'))
    janela = ler_janela(pasta)
    eps = {}
    for g in sorted({nome_seguro(x) for x in grupos.values() if nome_seguro(x)}):
        base = os.path.join(pasta, g)
        if not os.path.isdir(base):
            continue
        for raiz, _dirs, nomes in os.walk(base):
            for nome in nomes:
                ext = os.path.splitext(nome)[1].lower()
                m = PADRAO.match(os.path.splitext(nome)[0])
                if nome.startswith('.') or ext not in EXTENSOES or not m:
                    continue
                serie = formatar_serie(m.group(1), excecoes)
                chave = (serie.lower(), int(m.group(2)), int(m.group(3)))
                it = eps.setdefault(chave, {'serie': serie, 'grupo': g, 'temporada': int(m.group(2)),
                                            'episodio': int(m.group(3)), 'arquivos': [], 'baixando': None})
                caminho = os.path.join(raiz, nome)
                it['arquivos'].append(caminho)
                if it['baixando'] is None:
                    it['baixando'] = baixando(caminho, janela)
    return sorted(eps.values(), key=lambda e: (e['serie'].lower(), e['temporada'], e['episodio']))


def episodios_sem_legenda(eps):
    """Episodios da biblioteca com video pronto e SEM nenhuma legenda (usa a lista de listar_biblioteca)."""
    saida = []
    for e in eps:
        exts = [os.path.splitext(a)[1].lower() for a in e['arquivos']]
        videos = [a for a in e['arquivos'] if os.path.splitext(a)[1].lower() in ('.mkv', '.mp4', '.avi')]
        if videos and not any(x in LEGENDAS for x in exts) and not e['baixando']:
            saida.append(dict(e, video=videos[0]))
    return saida


def env_dicts(pasta):
    """.env candidatos (pasta do programa, a de cima, a pasta das series) para ler as credenciais."""
    base = os.path.dirname(sys.executable if getattr(sys, 'frozen', False) else os.path.abspath(sys.argv[0]))
    vistos, saida = set(), []
    for d in (base, os.path.dirname(base), pasta, os.path.dirname(pasta)):
        d = os.path.normcase(os.path.abspath(d))
        if d not in vistos:
            vistos.add(d)
            saida.append(ler_env(os.path.join(d, '.env')))
    return saida


def contar_por_grupo(eps):
    """{grupo: (episodios, series)} a partir da lista de listar_biblioteca."""
    ger = {}
    for e in eps:
        n, s = ger.setdefault(e['grupo'], [0, set()])
        ger[e['grupo']][0] += 1
        ger[e['grupo']][1].add(e['serie'].lower())
    return {g: (v[0], len(v[1])) for g, v in ger.items()}


def enviar_para_lixeira(caminho):
    """Envia o arquivo para a Lixeira do Windows (so biblioteca padrao). True se o arquivo saiu do lugar.
    Atencao: se o arquivo for maior que o limite da Lixeira, o Windows o exclui direto."""
    if sys.platform != 'win32':
        return False
    import ctypes
    from ctypes import wintypes

    class SHFILEOPSTRUCTW(ctypes.Structure):
        _pack_ = 1 if ctypes.sizeof(ctypes.c_void_p) == 4 else 8
        _fields_ = [('hwnd', wintypes.HWND), ('wFunc', wintypes.UINT), ('pFrom', wintypes.LPCWSTR),
                    ('pTo', wintypes.LPCWSTR), ('fFlags', ctypes.c_ushort), ('fAnyOperationsAborted', wintypes.BOOL),
                    ('hNameMappings', ctypes.c_void_p), ('lpszProgressTitle', wintypes.LPCWSTR)]
    op = SHFILEOPSTRUCTW()
    op.wFunc = 3                                   # FO_DELETE
    op.pFrom = os.path.abspath(caminho) + '\0'     # lista termina com duplo nulo
    op.fFlags = 0x40 | 0x10 | 0x4 | 0x400          # ALLOWUNDO | NOCONFIRMATION | SILENT | NOERRORUI
    r = ctypes.windll.shell32.SHFileOperationW(ctypes.byref(op))
    return r == 0 and not op.fAnyOperationsAborted and not os.path.exists(caminho)


def remover_episodio(pasta, ep, lixeira=True):
    """Remove o video e as legendas do episodio (Lixeira ou exclusao definitiva), grava assistidas_log.csv
    e apaga a pasta da serie se ficar vazia. Devolve (removidos, erros)."""
    removidos, erros = [], []
    for caminho in ep['arquivos']:
        try:
            if lixeira:
                if not enviar_para_lixeira(caminho):
                    raise OSError('nao foi possivel enviar para a Lixeira')
            else:
                os.remove(caminho)
            removidos.append(caminho)
        except OSError as e:
            erros.append(f'{os.path.basename(caminho)}: {e}')
    if removidos:
        log = os.path.join(dir_cfg(pasta), 'assistidas_log.csv')
        novo_log = not os.path.exists(log)
        try:
            with open(log, 'a', newline='', encoding='utf-8-sig' if novo_log else 'utf-8') as f:
                w = csv.writer(f, quoting=csv.QUOTE_ALL)
                if novo_log:
                    w.writerow(['Data', 'Serie', 'Temporada', 'Episodio', 'Arquivo', 'Destino'])
                for c in removidos:
                    w.writerow([datetime.now().strftime('%Y-%m-%dT%H:%M:%S'), ep['serie'], ep['temporada'],
                                ep['episodio'], os.path.relpath(c, pasta), 'Lixeira' if lixeira else 'Excluido'])
        except OSError:
            pass
        for c in removidos:                        # pasta da serie vazia some (a do grupo fica)
            d = os.path.dirname(c)
            if os.path.normcase(os.path.dirname(d)) == os.path.normcase(os.path.join(pasta, ep['grupo'])):
                try:
                    os.rmdir(d)
                except OSError:
                    pass
    return removidos, erros


# --------------------------------------------------------------------- GUI
class App(tk.Tk if tk else object):
    def __init__(self, pasta):
        super().__init__()
        self.pasta = pasta
        self.itens = []
        self.vistos = {}
        self.forcado = False
        self.title(f'Padronizar series  -  versao {VERSAO}')
        self.aplicar_icone()
        self.geometry('980x680')
        self.minsize(760, 520)

        self.abas = ttk.Notebook(self)
        self.abas.pack(fill='both', expand=True)
        aba = ttk.Frame(self.abas)
        self.abas.add(aba, text='Padronizar')

        topo = ttk.Frame(aba, padding=(10, 10, 10, 4))
        topo.pack(fill='x')
        ttk.Label(topo, text='Pasta:').pack(side='left')
        self.var_pasta = tk.StringVar(value=pasta)
        ttk.Entry(topo, textvariable=self.var_pasta, state='readonly').pack(side='left', fill='x', expand=True, padx=6)
        ttk.Button(topo, text='Escolher...', command=self.escolher_pasta).pack(side='left')

        barra = ttk.Frame(aba, padding=(10, 4))
        barra.pack(fill='x')
        ttk.Button(barra, text='Atualizar', command=lambda: self.atualizar(forcar=True)).pack(side='left')
        self.btn_aplicar = ttk.Button(barra, text='Aplicar', command=self.aplicar_tudo)
        self.btn_aplicar.pack(side='left', padx=6)
        ttk.Button(barra, text='Desfazer ultimo lote', command=self.desfazer_tudo).pack(side='left')
        ttk.Button(barra, text='Editar grupos', command=lambda: self.editar('padronizar_grupos.txt')).pack(side='left', padx=(18, 0))
        ttk.Button(barra, text='Editar excecoes', command=lambda: self.editar('padronizar_excecoes.txt')).pack(side='left', padx=6)

        mon = ttk.Frame(aba, padding=(10, 2))
        mon.pack(fill='x')
        self.var_mon = tk.BooleanVar(value=False)
        self.var_auto = tk.BooleanVar(value=True)
        self.var_seg = tk.IntVar(value=60)
        ttk.Checkbutton(mon, text='Monitorar a pasta a cada', variable=self.var_mon, command=self.ciclo_monitor).pack(side='left')
        ttk.Spinbox(mon, from_=5, to=3600, width=5, textvariable=self.var_seg).pack(side='left', padx=4)
        ttk.Label(mon, text='s').pack(side='left')
        ttk.Checkbutton(mon, text='aplicar automaticamente o que estiver OK', variable=self.var_auto).pack(side='left', padx=14)

        paineis = ttk.PanedWindow(aba, orient='vertical')
        paineis.pack(fill='both', expand=True, padx=10, pady=6)

        quadro = ttk.LabelFrame(paineis, text='Pendentes e em andamento', padding=4)
        self.tree = ttk.Treeview(quadro, columns=('orig', 'novo', 'status'), show='headings', selectmode='extended')
        for c, t, w in (('orig', 'Nome atual', 330), ('novo', 'Novo nome / destino', 360), ('status', 'Situacao', 230)):
            self.tree.heading(c, text=t)
            self.tree.column(c, width=w, anchor='w')
        sb = ttk.Scrollbar(quadro, orient='vertical', command=self.tree.yview)
        self.tree.configure(yscrollcommand=sb.set)
        self.tree.pack(side='left', fill='both', expand=True)
        sb.pack(side='left', fill='y')
        self.tree.tag_configure('alerta', foreground='#b45309')
        paineis.add(quadro, weight=3)

        quadro2 = ttk.LabelFrame(paineis, text='Concluidos com sucesso (a partir do log)', padding=4)
        self.tree_hist = ttk.Treeview(quadro2, columns=('hora', 'de', 'para'), show='headings', selectmode='extended')
        for c, t, w in (('hora', 'Quando', 120), ('de', 'De', 320), ('para', 'Para', 480)):
            self.tree_hist.heading(c, text=t)
            self.tree_hist.column(c, width=w, anchor='w')
        sb2 = ttk.Scrollbar(quadro2, orient='vertical', command=self.tree_hist.yview)
        self.tree_hist.configure(yscrollcommand=sb2.set)
        self.tree_hist.pack(side='left', fill='both', expand=True)
        sb2.pack(side='left', fill='y')
        self.tree_hist.tag_configure('ok', foreground='#15803d')
        paineis.add(quadro2, weight=2)

        self.var_msg = tk.StringVar()
        ttk.Label(aba, textvariable=self.var_msg, anchor='w', padding=(10, 4)).pack(fill='x')

        self.biblioteca = Biblioteca(self.abas, self)
        self.abas.add(self.biblioteca, text='Para assistir')
        self.aba_legendas = AbaLegendas(self.abas, self)
        self.abas.add(self.aba_legendas, text='Legendas')
        self.abas.bind('<<NotebookTabChanged>>', self.ao_trocar_aba)
        self.atualizar()

    def ao_trocar_aba(self, _evento=None):
        if self.abas.select() == str(self.biblioteca):      # ao abrir a aba, le a pasta de novo
            self.biblioteca.atualizar()
        elif self.abas.select() == str(self.aba_legendas):
            self.aba_legendas.atualizar()

    def aplicar_icone(self):
        # icone.ico na mesma pasta do script (se nao existir, segue com o icone padrao)
        base = getattr(sys, '_MEIPASS', os.path.dirname(os.path.abspath(__file__)))   # _MEIPASS = dentro do .exe
        ico = os.path.join(base, 'icone.ico')
        if not os.path.exists(ico):
            return
        try:
            if sys.platform == 'win32':
                import ctypes   # separa do agrupamento do Python na barra de tarefas
                ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID('pj.padronizar.series')
            self.iconbitmap(default=ico)
        except Exception:
            pass

    # -- acoes
    def escolher_pasta(self):
        p = filedialog.askdirectory(initialdir=self.pasta, title='Pasta das series')
        if p:
            self.pasta = os.path.normpath(p)
            self.var_pasta.set(self.pasta)
            self.atualizar()

    def atualizar(self, forcar=False):
        """forcar=True (botao Atualizar): nao espera a janela de estabilidade; o monitor usa forcar=False."""
        self.forcado = forcar
        try:
            movidos = organizar_pasta(self.pasta)
            garantir_config(self.pasta)
            self.itens, sem_grupo = escanear(self.pasta, self.vistos, forcar=forcar)
        except OSError as e:
            self.var_msg.set(f'Erro ao ler a pasta: {e}')
            return
        self.tree.delete(*self.tree.get_children())
        for it in self.itens:
            self.tree.insert('', 'end', values=(it['original'], it['novo'], it['status']),
                             tags=() if it['status'] == 'OK' else ('alerta',))
        msg = f"{sum(i['status'] == 'OK' for i in self.itens)} arquivo(s) prontos, {len(self.itens)} na lista."
        if sem_grupo:
            msg += '  Sem grupo (nao movidas): ' + ', '.join(sorted(sem_grupo)) + '.'
            try:
                novas = registrar_sem_grupo(self.pasta, sem_grupo)
            except OSError:
                novas = []
            if novas:
                msg += '  Adicionada(s) comentada(s) em padronizar_grupos.txt: ' + ', '.join(novas) + '.'
        if movidos:
            msg += f'  Organizados em {PASTA_FERRAMENTAS}: {len(movidos)} arquivo(s) do programa.'
        if forcar:
            msg += '  (atualizacao manual: nao espera a janela de estabilidade; arquivos abertos por outro programa continuam protegidos)'
        self.var_msg.set(msg + f'  Atualizado as {datetime.now():%H:%M:%S}.')
        self.btn_aplicar.state(['!disabled' if any(i['status'] == 'OK' for i in self.itens) else 'disabled'])
        self.carregar_historico()

    def carregar_historico(self):
        self.tree_hist.delete(*self.tree_hist.get_children())
        for l in ler_historico(self.pasta):
            try:
                quando = datetime.strptime(l['Data'], '%Y-%m-%dT%H:%M:%S').strftime('%d/%m %H:%M:%S')
            except (ValueError, KeyError, TypeError):
                quando = l.get('Data', '')
            self.tree_hist.insert('', 'end', values=(quando, l.get('Original', ''), l.get('Novo', '')), tags=('ok',))

    def aplicar_tudo(self, silencioso=False):
        feitos, erros = aplicar(self.pasta, self.itens, forcar=self.forcado)
        self.atualizar()
        resumo = f'{feitos} arquivo(s) renomeado(s)/movido(s).'
        self.var_msg.set(resumo + '  ' + self.var_msg.get())
        if erros:
            messagebox.showwarning('Alguns arquivos falharam', '\n'.join(erros))
        elif not silencioso and feitos:
            messagebox.showinfo('Concluido', resumo)

    def desfazer_tudo(self):
        if not messagebox.askyesno('Desfazer', 'Voltar todos os arquivos do log aos nomes e pastas originais?'):
            return
        feitos, erros = desfazer(self.pasta)
        self.atualizar()
        if erros:
            messagebox.showwarning('Desfazer', '\n'.join(erros))
        else:
            messagebox.showinfo('Desfazer', f'{feitos} arquivo(s) restaurado(s).')

    def editar(self, arquivo):
        caminho = os.path.join(dir_cfg(self.pasta), arquivo)
        garantir_config(self.pasta)
        with open(caminho, encoding='utf-8-sig') as f:
            texto = f.read()
        jan = tk.Toplevel(self)
        jan.title(arquivo)
        jan.geometry('560x420')
        caixa = tk.Text(jan, wrap='none', font=('Consolas', 10), undo=True)
        caixa.insert('1.0', texto)
        caixa.pack(fill='both', expand=True, padx=8, pady=8)

        def salvar():
            salvar_com_backup(caminho, caixa.get('1.0', 'end-1c') + '\n')
            jan.destroy()
            self.atualizar()
        ttk.Button(jan, text='Salvar (guarda .bak do anterior)', command=salvar).pack(pady=(0, 8))

    def ciclo_monitor(self):
        if getattr(self, '_job', None):          # evita dois ciclos ao ligar/desligar rapido
            self.after_cancel(self._job)
            self._job = None
        if not self.var_mon.get():
            return
        self.atualizar()
        if self.var_auto.get() and any(i['status'] == 'OK' for i in self.itens):
            self.aplicar_tudo(silencioso=True)
        self._job = self.after(max(5, self.var_seg.get()) * 1000, self.ciclo_monitor)


class AbaLegendas(ttk.Frame if tk else object):
    """Aba 'Legendas': procura LEGENDAS NOVAS no Legendas.net das series que estao nos grupos
    (Eu / Eu e Esposa), sem digitar nada. "Nova" = enviada depois da ultima vez que voce baixou/ignorou
    (guardado em legendas_estado.json, na pasta _Organizador). Na primeira busca de cada serie valem as 10 mais recentes."""
    PRIMEIRA_VEZ = 10
    PERIODOS = ['Desde a ultima busca', 'Hoje', 'Desde ontem', 'Ultimos 3 dias', 'Ultimos 7 dias',
                'Ultimos 30 dias', 'Desde a data (AAAA-MM-DD) ->']

    def _corte(self):
        """Data minima (AAAA-MM-DD) do periodo escolhido; None = 'desde a ultima busca'; False = data invalida."""
        p, hoje = self.var_per.get(), datetime.now()
        dias = {'Hoje': 0, 'Desde ontem': 1, 'Ultimos 3 dias': 2, 'Ultimos 7 dias': 6, 'Ultimos 30 dias': 29}
        if p in dias:
            return (hoje - timedelta(days=dias[p])).strftime('%Y-%m-%d')
        if p == self.PERIODOS[-1]:
            try:
                return datetime.strptime(self.var_data.get().strip(), '%Y-%m-%d').strftime('%Y-%m-%d')
            except ValueError:
                return False
        return None

    def __init__(self, master, app):
        super().__init__(master)
        self.app = app
        self.linhas = {}
        self.fila = queue.Queue()
        self.ativo = False
        self.parar = False
        self.var_msg = tk.StringVar()

        barra = ttk.Frame(self, padding=(10, 10, 10, 4))
        barra.pack(fill='x')
        self.btn_buscar = ttk.Button(barra, text='Buscar legendas novas', command=self.buscar)
        self.btn_buscar.pack(side='left')
        ttk.Label(barra, text='Periodo:').pack(side='left', padx=(14, 4))
        self.var_per = tk.StringVar(value=self.PERIODOS[0])
        cb = ttk.Combobox(barra, textvariable=self.var_per, values=self.PERIODOS, state='readonly', width=22)
        cb.pack(side='left')
        self.var_data = tk.StringVar(value=datetime.now().strftime('%Y-%m-%d'))
        self.ent_data = ttk.Entry(barra, textvariable=self.var_data, width=11, state='disabled')
        self.ent_data.pack(side='left', padx=4)
        cb.bind('<<ComboboxSelected>>', lambda e: self.ent_data.configure(
            state='normal' if self.var_per.get() == self.PERIODOS[-1] else 'disabled'))
        self.btn_baixar = ttk.Button(barra, text='Baixar selecionadas', command=self.baixar)
        self.btn_baixar.pack(side='left', padx=6)
        self.btn_ign = ttk.Button(barra, text='Ignorar selecionadas', command=self.ignorar)
        self.btn_ign.pack(side='left')
        self.btn_parar = ttk.Button(barra, text='Parar', command=lambda: setattr(self, 'parar', True), state='disabled')
        self.btn_parar.pack(side='left', padx=6)
        ttk.Label(self, text='Procura, em todas as series dos grupos, legendas enviadas depois da ultima busca. '
                             'Credenciais: LEGENDAS_EMAIL e LEGENDAS_SENHA no .env.',
                  padding=(10, 0)).pack(fill='x')

        quadro = ttk.Frame(self, padding=(10, 6))
        quadro.pack(fill='both', expand=True)
        cols = (('grupo', 'Grupo', 100), ('serie', 'Serie', 220), ('ep', 'Episodio', 80), ('env', 'Enviada', 85),
                ('rel', 'Versao (release)', 240), ('sit', 'Situacao', 230))
        self.tree = ttk.Treeview(quadro, columns=[c[0] for c in cols], show='headings', selectmode='extended')
        for c, t, w in cols:
            self.tree.heading(c, text=t)
            self.tree.column(c, width=w, anchor='w')
        sb = ttk.Scrollbar(quadro, orient='vertical', command=self.tree.yview)
        self.tree.configure(yscrollcommand=sb.set)
        self.tree.pack(side='left', fill='both', expand=True)
        sb.pack(side='left', fill='y')
        self.tree.tag_configure('ok', foreground='#15803d')
        self.tree.tag_configure('erro', foreground='#b45309')
        ttk.Label(self, textvariable=self.var_msg, anchor='w', padding=(10, 4)).pack(fill='x')

    def atualizar(self):
        pass        # a busca e sob demanda (consulta a internet)

    # ---- estado (o que ja foi visto)
    def _arq_estado(self):
        return os.path.join(dir_cfg(self.app.pasta), 'legendas_estado.json')

    def _ler_estado(self):
        try:
            with open(self._arq_estado(), encoding='utf-8') as f:
                return json.load(f)
        except (OSError, ValueError):
            return {}

    def _gravar_estado(self, est):
        try:
            os.makedirs(dir_cfg(self.app.pasta), exist_ok=True)
            with open(self._arq_estado(), 'w', encoding='utf-8') as f:
                json.dump(est, f, ensure_ascii=False, indent=1)
        except OSError:
            pass

    def _travar(self, ocupado):
        self.ativo = ocupado
        for b in (self.btn_buscar, self.btn_baixar, self.btn_ign):
            b.configure(state='disabled' if ocupado else 'normal')
        self.btn_parar.configure(state='normal' if ocupado else 'disabled')

    def _credenciais(self):
        if legendas_serie is None:
            messagebox.showerror('Legendas', 'Modulo legendas_serie.py nao encontrado ao lado do programa.')
            return None
        email, senha = legendas_serie.credenciais(env_dicts(self.app.pasta))
        if not email or not senha:
            messagebox.showwarning('Legendas', 'Defina LEGENDAS_EMAIL e LEGENDAS_SENHA no .env '
                                   '(por exemplo em C:\\Projetos\\.env) e tente de novo.')
            return None
        return email, senha

    # ---- buscar
    def buscar(self):
        if self.ativo:
            return
        cred = self._credenciais()
        if not cred:
            return
        try:
            eps = listar_biblioteca(self.app.pasta)
            cfg = dir_cfg(self.app.pasta)
            grupos = ler_config(os.path.join(cfg, 'padronizar_grupos.txt'))
        except OSError as e:
            self.var_msg.set(f'Erro ao ler a pasta: {e}')
            return
        series = {}        # serie (minusculas) -> (nome, grupo)
        for nome, g in grupos.items():
            if nome_seguro(g):
                series[nome.lower()] = (nome, nome_seguro(g))
        for e in eps:
            series.setdefault(e['serie'].lower(), (e['serie'], e['grupo']))
        corte = self._corte()
        if corte is False:
            messagebox.showwarning('Legendas', 'Data invalida. Use AAAA-MM-DD, por exemplo 2026-11-29.')
            return
        self.tree.delete(*self.tree.get_children())
        self.linhas = {}
        self._travar(True)
        self.parar = False
        threading.Thread(target=self.trabalho_busca, args=(cred, sorted(series.values()), eps, self._ler_estado(), corte), daemon=True).start()
        self.after(150, self.drenar)

    def trabalho_busca(self, cred, series, eps, estado, corte=None):
        cli = legendas_serie.Cliente(*cred)
        por_ep = {(e['serie'].lower(), e['temporada'], e['episodio']): e for e in eps}
        hoje = datetime.now().strftime('%Y-%m-%d')
        sem_data = 0
        campos_logados = False
        try:
            for n, (nome, grupo) in enumerate(series, 1):
                if self.parar:
                    break
                self.fila.put(('msg', f'Procurando {n}/{len(series)}: {nome} (cada serie leva ~20 s; limite da API)'))
                try:
                    est = estado.get(nome.lower()) or {}
                    tid = est.get('tmdb') or cli.achar_serie(nome)
                    if tid is None:
                        self.fila.put(('resumo', nome, grupo, 'serie nao encontrada no Legendas.net', 'erro'))
                        continue
                    est['tmdb'] = tid
                    estado[nome.lower()] = est
                    itens = cli.legendas_da_serie(tid)
                    if 'piso' not in est:
                        ids = sorted((legendas_serie._id(i) for i in itens), reverse=True)
                        est.update(piso=(ids[min(self.PRIMEIRA_VEZ, len(ids)) - 1] if ids else 0), tratadas=[])
                        self.fila.put(('estado', estado))
                    # data de cada legenda: a da API, ou (se a API nao informa) o dia em que o programa a viu pela 1a vez
                    if not campos_logados and itens:
                        campos_logados = True
                        self._log_erro('(diagnostico)', 'campos de uma legenda da API: ' + ', '.join(
                            f'{k}={str(v)[:40]!r}' for k, v in itens[0].items()))
                    if est.get('vistas_v') != 2:          # versao anterior marcava tudo como 'de hoje': recomeca
                        est['vistas'], est['vistas_v'] = {}, 2
                        primeira = True
                    else:
                        primeira = not est['vistas']
                    vistas = est['vistas']
                    for i in itens:
                        d = legendas_serie.data_envio(i)
                        if not d:
                            # 1a vez que ve a serie: o que ja existe vale como 'anterior' (so as proximas contam como novas)
                            d = vistas.setdefault(str(legendas_serie._id(i)), '0000-00-00' if primeira else hoje)
                            sem_data += 1
                            i['_data_vista'] = d
                    if len(vistas) > 600:
                        for k in sorted(vistas, key=int)[:len(vistas) - 600]:
                            del vistas[k]
                    if corte is None:
                        novas = [i for i in itens if legendas_serie._id(i) >= est['piso'] and legendas_serie._id(i) not in est['tratadas']]
                    else:
                        novas = [i for i in itens if (legendas_serie.data_envio(i) or i.get('_data_vista', '')) >= corte]
                    melhor = {}
                    for i in novas:        # um por episodio (a mais recente); conta as opcoes
                        k = (i['season'], i['episode'])
                        melhor.setdefault(k, [i, 0])[1] += 1
                    self.fila.put(('resumo', nome, grupo,
                                   f'{len(melhor)} episodio(s) com legenda nova' if melhor else 'nenhuma legenda no periodo',
                                   'ok' if melhor else ''))
                    for (t, ep), (it, qtd) in sorted(melhor.items()):
                        e = por_ep.get((nome.lower(), t, ep))
                        video = next((a for a in (e['arquivos'] if e else [])
                                      if os.path.splitext(a)[1].lower() in ('.mkv', '.mp4', '.avi')), None)
                        tem_srt = bool(e) and any(os.path.splitext(a)[1].lower() in LEGENDAS for a in e['arquivos'])
                        sit = ('sem o video ainda' if not video else
                               ('video com legenda (esta e mais nova)' if tem_srt else 'video SEM legenda'))
                        if qtd > 1:
                            sit += f' - {qtd} versoes'
                        self.fila.put(('linha', dict(serie=nome, grupo=grupo, temporada=t, episodio=ep, item=it,
                                                     video=video, tem_srt=tem_srt, sit=sit)))
                except legendas_serie.LegendasErro as ex:
                    self._log_erro(nome, traceback.format_exc())
                    self.fila.put(('resumo', nome, grupo, f'erro: {ex}', 'erro'))
                    if '/login' in str(ex):
                        self.fila.put(('msg', 'Login recusado: confira LEGENDAS_EMAIL / LEGENDAS_SENHA no .env.'))
                        break
                except Exception as ex:
                    self._log_erro(nome, traceback.format_exc())
                    self.fila.put(('resumo', nome, grupo, f'erro: {ex}', 'erro'))
            self.fila.put(('estado', estado))
            if sem_data:
                self.fila.put(('msg', 'A API nao informa a data de envio: o periodo usa o dia em que o programa viu a legenda '
                                      'pela 1a vez. Esta busca registrou o que ja existe; so o que surgir depois aparece em Hoje/Ontem.'))
        finally:
            self.fila.put(('fim', 'busca'))

    def _log_erro(self, nome, texto):
        try:
            with open(os.path.join(dir_cfg(self.app.pasta), 'legendas_erros.log'), 'a', encoding='utf-8') as f:
                f.write(f"{datetime.now():%Y-%m-%d %H:%M:%S} {nome}\n{texto}\n")
        except OSError:
            pass

    # ---- baixar / ignorar
    def baixar(self):
        if self.ativo:
            return
        sel = [i for i in self.tree.selection() if i in self.linhas]
        if not sel:
            self.var_msg.set('Selecione as legendas na lista (Ctrl/Shift para varias).')
            return
        cred = self._credenciais()
        if not cred:
            return
        self._travar(True)
        self.parar = False
        threading.Thread(target=self.trabalho_baixar, args=(cred, sel, self._ler_estado()), daemon=True).start()
        self.after(150, self.drenar)

    def trabalho_baixar(self, cred, sel, estado):
        cli = legendas_serie.Cliente(*cred)
        try:
            for iid in sel:
                if self.parar:
                    break
                L = self.linhas[iid]
                if not L['video']:
                    self.fila.put(('sit', iid, 'sem o video: nada baixado (aguarde o video)', 'erro'))
                    continue
                destino = os.path.splitext(L['video'])[0] + '.srt'
                try:
                    if os.path.exists(destino):         # guarda a antiga antes de trocar
                        bk = os.path.join(dir_cfg(self.app.pasta), 'backups_legendas')
                        os.makedirs(bk, exist_ok=True)
                        shutil.copy2(destino, os.path.join(bk, datetime.now().strftime('%Y%m%d-%H%M%S_') + os.path.basename(destino)))
                    cli.baixar_srt(L['item'], destino)
                    est = estado.setdefault(L['serie'].lower(), {'piso': 0, 'tratadas': []})
                    est['tratadas'].append(legendas_serie._id(L['item']))
                    self.fila.put(('estado', estado))
                    self.fila.put(('sit', iid, 'baixada: ' + os.path.basename(destino), 'ok'))
                except Exception as ex:
                    self.fila.put(('sit', iid, f'erro: {ex}', 'erro'))
        finally:
            self.fila.put(('fim', 'baixar'))

    def ignorar(self):
        sel = [i for i in self.tree.selection() if i in self.linhas]
        estado = self._ler_estado()
        for iid in sel:
            L = self.linhas.pop(iid)
            est = estado.setdefault(L['serie'].lower(), {'piso': 0, 'tratadas': []})
            est['tratadas'].append(legendas_serie._id(L['item']))
            self.tree.delete(iid)
        self._gravar_estado(estado)
        self.var_msg.set(f'{len(sel)} ignorada(s): nao aparecem mais como novas.')

    # ---- fila -> tela
    def drenar(self):
        fim = None
        try:
            while True:
                m = self.fila.get_nowait()
                if m[0] == 'fim':
                    fim = m[1]
                elif m[0] == 'msg':
                    self.var_msg.set(m[1])
                elif m[0] == 'estado':
                    self._gravar_estado(m[1])
                elif m[0] == 'resumo':
                    _, nome, grupo, texto, tag = m
                    self.tree.insert('', 'end', values=(grupo, nome, '', '', '', texto), tags=(tag,) if tag else ())
                elif m[0] == 'linha':
                    L = m[1]
                    iid = self.tree.insert('', 'end', values=(
                        L['grupo'], L['serie'], f"S{L['temporada']:02d}E{L['episodio']:02d}",
                        legendas_serie.data_envio(L['item']) or (('vista ' + L['item']['_data_vista']) if L['item'].get('_data_vista', '0')[:1] != '0' else 'anterior'), L['item'].get('release_name') or '', L['sit']))
                    self.linhas[iid] = L
                elif m[0] == 'sit':
                    _, iid, texto, tag = m
                    if self.tree.exists(iid):
                        self.tree.set(iid, 'sit', texto)
                        self.tree.item(iid, tags=(tag,))
        except queue.Empty:
            pass
        if fim is None:
            self.after(150, self.drenar)
            return
        self._travar(False)
        if fim == 'busca':
            n = len(self.linhas)
            if n:
                self.var_msg.set(f'{n} legenda(s) encontrada(s) no periodo.')
            elif self.var_msg.get().startswith('A API nao informa'):
                pass
            else:
                self.var_msg.set('Nenhuma legenda no periodo escolhido.')
        else:
            self.var_msg.set('Download concluido. Verde = baixada; laranja = nao foi possivel.')
            self.app.biblioteca.atualizar()


class Biblioteca(ttk.Frame if tk else object):
    """Aba 'Para assistir': um cartao por episodio (nome, temporada, episodio) com a opcao Assistida.
    Ao marcar, o video e a legenda sao removidos da pasta e a lista e atualizada."""
    LARGURA = 220

    def __init__(self, master, app):
        super().__init__(master)
        self.app = app
        self.eps = []
        self.colunas = 0
        self.var_busca = tk.StringVar()
        self.var_lixeira = tk.BooleanVar(value=True)
        self.var_confirma = tk.BooleanVar(value=True)    # padrao: pergunta antes de apagar
        self.var_msg = tk.StringVar()
        self.var_cont = tk.StringVar()

        topo = ttk.Frame(self, padding=(10, 10, 10, 4))
        topo.pack(fill='x')
        ttk.Label(topo, text='Buscar:').pack(side='left')
        ttk.Entry(topo, textvariable=self.var_busca, width=26).pack(side='left', padx=6)
        self.var_busca.trace_add('write', lambda *_: self.desenhar())
        ttk.Button(topo, text='Atualizar', command=self.atualizar).pack(side='left')
        ttk.Checkbutton(topo, text='Enviar para a Lixeira', variable=self.var_lixeira).pack(side='left', padx=(18, 0))
        ttk.Checkbutton(topo, text='Perguntar antes de apagar', variable=self.var_confirma).pack(side='left', padx=10)

        ttk.Label(self, textvariable=self.var_cont, font=('Segoe UI', 10, 'bold'), padding=(10, 0, 10, 2)).pack(fill='x')

        # abas por grupo (Todos / Eu / Eu e Esposa ...): so a barra de abas, os cartoes ficam logo abaixo
        self.abas_grupo = ttk.Notebook(self)
        self.abas_grupo.pack(fill='x', padx=10)
        self._abas = []                 # nomes dos grupos, na ordem das abas (a aba 0 e "Todos")
        self._montando = False
        self.abas_grupo.bind('<<NotebookTabChanged>>', lambda e: None if self._montando else self.desenhar())

        corpo = ttk.Frame(self)
        corpo.pack(fill='both', expand=True, padx=10, pady=6)
        self.canvas = tk.Canvas(corpo, highlightthickness=0)
        sb = ttk.Scrollbar(corpo, orient='vertical', command=self.canvas.yview)
        self.canvas.configure(yscrollcommand=sb.set)
        sb.pack(side='right', fill='y')
        self.canvas.pack(side='left', fill='both', expand=True)
        self.area = ttk.Frame(self.canvas)
        self.janela = self.canvas.create_window((0, 0), window=self.area, anchor='nw')
        self.area.bind('<Configure>', lambda e: self.canvas.configure(scrollregion=self.canvas.bbox('all')))
        self.canvas.bind('<Configure>', self.ao_redimensionar)
        self.canvas.bind('<Enter>', lambda e: self.canvas.bind_all('<MouseWheel>', self.rolar))
        self.canvas.bind('<Leave>', lambda e: self.canvas.unbind_all('<MouseWheel>'))
        ttk.Label(self, textvariable=self.var_msg, anchor='w', padding=(10, 4)).pack(fill='x')

    def rolar(self, evento):
        self.canvas.yview_scroll(-1 if evento.delta > 0 else 1, 'units')

    def ao_redimensionar(self, evento):
        self.canvas.itemconfigure(self.janela, width=evento.width)
        cols = max(1, evento.width // (self.LARGURA + 12))
        if cols != self.colunas:
            self.desenhar()

    def atualizar(self):
        try:
            self.eps = listar_biblioteca(self.app.pasta)
        except OSError as e:
            self.var_msg.set(f'Erro ao ler a pasta: {e}')
            return
        self.montar_abas_grupo()
        self.desenhar()

    def grupo_atual(self):
        """Grupo da aba selecionada (None = Todos)."""
        try:
            i = self.abas_grupo.index(self.abas_grupo.select())
        except tk.TclError:
            return None
        return self._abas[i - 1] if 0 < i <= len(self._abas) else None

    def montar_abas_grupo(self):
        """Uma aba por grupo existente (Eu primeiro, depois Eu e Esposa e os demais), mais 'Todos'."""
        cont = contar_por_grupo(self.eps)
        nomes = sorted(cont, key=lambda n: (n.lower() != 'eu', n.lower() != 'eu e esposa', n.lower()))
        atual = self.grupo_atual()
        self._montando = True
        try:
            if nomes != self._abas or len(self.abas_grupo.tabs()) != len(nomes) + 1:
                for t in self.abas_grupo.tabs():
                    self.abas_grupo.forget(t)
                self._abas = nomes
                for _ in range(len(nomes) + 1):
                    self.abas_grupo.add(ttk.Frame(self.abas_grupo, height=1), text='')
                if atual in nomes:
                    self.abas_grupo.select(nomes.index(atual) + 1)
            self.abas_grupo.tab(0, text=f'Todos ({len(self.eps)})')
            for i, g in enumerate(nomes, start=1):
                self.abas_grupo.tab(i, text=f'{g} ({cont[g][0]})')
        finally:
            self._montando = False

    def desenhar(self):
        for w in self.area.winfo_children():
            w.destroy()
        busca = self.var_busca.get().strip().lower()
        grupo = self.grupo_atual()
        lista = [e for e in self.eps if busca in e['serie'].lower() and (grupo is None or e['grupo'] == grupo)]
        self.colunas = max(1, self.canvas.winfo_width() // (self.LARGURA + 12))
        for i in range(self.colunas):
            self.area.columnconfigure(i, weight=1, uniform='cartao')
        for n, ep in enumerate(lista):
            self.cartao(ep).grid(row=n // self.colunas, column=n % self.colunas, padx=6, pady=6, sticky='nsew')
        total = len(self.eps)
        self.var_cont.set(self.quantitativos())
        self.var_msg.set(f'{len(lista)} episodio(s) para assistir' + (f' (de {total})' if len(lista) != total else '')
                         + (f' em "{grupo}"' if grupo else '')
                         + f'.  Atualizado as {datetime.now():%H:%M:%S}.')

    def quantitativos(self):
        """'Eu: N episodios (S series)  |  Eu e Esposa: ...' - de todos os episodios, sem considerar a busca."""
        cont = contar_por_grupo(self.eps)
        nomes = sorted(cont, key=lambda n: (n.lower() != 'eu', n.lower() != 'eu e esposa', n.lower()))
        partes = [f"{g}: {cont[g][0]}" for g in nomes]
        return '   |   '.join(partes + [f'Total: {len(self.eps)}']) if partes else 'Nenhum episodio nos grupos.'

    def cartao(self, ep):
        c = ttk.Frame(self.area, relief='solid', borderwidth=1, padding=10)
        ttk.Label(c, text=ep['serie'], font=('Segoe UI', 11, 'bold'), wraplength=self.LARGURA - 20,
                  justify='left').pack(anchor='w')
        ttk.Label(c, text=f"Temporada {ep['temporada']}  ·  Episodio {ep['episodio']}").pack(anchor='w', pady=(4, 8))
        var = tk.BooleanVar(value=False)
        txt = 'Assistida' if not ep['baixando'] else f"Baixando ({ep['baixando']})"
        cb = ttk.Checkbutton(c, text=txt, variable=var, command=lambda: self.marcar(ep, var))
        if ep['baixando']:
            cb.state(['disabled'])
        cb.pack(anchor='w')
        return c

    def marcar(self, ep, var):
        if not var.get():
            return
        lixeira = self.var_lixeira.get()
        if self.var_confirma.get():
            nomes = '\n'.join('  - ' + os.path.basename(a) for a in ep['arquivos'])
            destino = 'enviados para a Lixeira' if lixeira else 'EXCLUIDOS DEFINITIVAMENTE'
            aviso = ('\n\nArquivos muito grandes podem ser excluidos direto se nao couberem na Lixeira.'
                     if lixeira else '')
            if not messagebox.askyesno('Marcar como assistida',
                                       f"{ep['serie']}  T{ep['temporada']:02d}E{ep['episodio']:02d}\n\n"
                                       f'Estes arquivos serao {destino}:\n{nomes}{aviso}\n\nContinuar?'):
                var.set(False)
                return
        removidos, erros = remover_episodio(self.app.pasta, ep, lixeira)
        self.atualizar()
        resumo = f"{ep['serie']} T{ep['temporada']:02d}E{ep['episodio']:02d}: {len(removidos)} arquivo(s) removido(s)."
        self.var_msg.set(resumo + '  ' + self.var_msg.get())
        if erros:
            messagebox.showwarning('Alguns arquivos nao foram removidos', '\n'.join(erros))


PASTA_PADRAO_EXE = r'C:\Séries'



def ler_env(caminho):
    """Le um .env simples (CHAVE=valor); devolve dict (vazio se nao existir)."""
    env = {}
    try:
        with open(caminho, encoding='utf-8-sig') as f:
            for linha in f:
                m = re.match(r'^\s*(?:export\s+)?([A-Za-z_][A-Za-z0-9_.\-]*)\s*=\s*(.*?)\s*$', linha)
                if m and not linha.lstrip().startswith('#'):
                    env[m.group(1)] = m.group(2).strip('"\'')
    except OSError:
        pass
    return env


def pasta_das_series():
    """Onde estao as series (Eu / Eu e Esposa ...). Ordem:
    1) argumento da linha de comando;
    2) variavel SERIES_PASTA (ambiente, ou .env ao lado do programa, ou na pasta de cima, ex.: C:\\Projetos\\.env);
    3) a propria pasta do programa, se ela tiver _Organizador (programa dentro da pasta das series);
    4) C:\\Séries."""
    if len(sys.argv) > 1 and os.path.isdir(sys.argv[1]):
        return os.path.abspath(sys.argv[1])
    base = os.path.dirname(sys.executable if getattr(sys, 'frozen', False) else os.path.abspath(sys.argv[0]))
    cand = os.environ.get('SERIES_PASTA')
    for pasta_env in (base, os.path.dirname(base)):
        if not cand:
            cand = ler_env(os.path.join(pasta_env, '.env')).get('SERIES_PASTA')
    if cand and os.path.isdir(cand):
        return os.path.abspath(cand)
    if os.path.isdir(os.path.join(base, PASTA_FERRAMENTAS)):
        return base
    return PASTA_PADRAO_EXE


def main():
    App(pasta_das_series()).mainloop()


if __name__ == '__main__':
    main()
