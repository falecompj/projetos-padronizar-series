#!/usr/bin/env python3
"""Padronizador de series (GUI).

Renomeia para "Nome da Serie SxxEyy.ext" e move para a pasta do grupo (Eu / Eu e Esposa).
Aba "Para assistir": cartoes com serie, temporada e episodio; ao marcar "Assistida" o video e a legenda
sao removidos (Lixeira) e a lista e atualizada (registro na tabela assistidas do banco).
Le a pasta a cada atualizacao, entao arquivos novos sao detectados sozinhos.

Tudo (grupos, excecoes, ultimos vistos, configuracao, log de renomeacao, assistidas e estado das legendas)
fica no banco SQLite padronizar.db, na pasta _Organizador (padronizar_db.py). Os botoes "Editar grupos" e
"Editar excecoes" abrem o conteudo como texto "Serie = Valor" e gravam de volta no banco (com backup do anterior).
Na primeira execucao os arquivos antigos (.txt/.csv/.json) sao importados e movidos para _Organizador\\backups.
Somente biblioteca padrao (tkinter, sqlite3).
"""
import os
import re
import unicodedata
import shutil
import sys
import queue
import threading
import time
import traceback
from urllib.parse import unquote, urlsplit
from datetime import datetime

try:
    import legendas_serie
except ImportError:
    legendas_serie = None

import padronizar_db as pdb
import padronizar_cores as cores
from padronizar_ui import ajustar_colunas
try:
    import padronizar_extras as ext
except ImportError:
    ext = None
try:
    import padronizar_avisos as avisos         # Telegram, resumo, backup, painel/.ics
    import controle_agente                     # rotinas em segundo plano (tambem usadas pela janela)
except ImportError:
    avisos = controle_agente = None
try:
    import padronizar_bot                      # comandos do Telegram (bot como controle de series)
except ImportError:
    padronizar_bot = None
try:
    import padronizar_telas
except ImportError:      # sem tkinter (testes da logica) ou modulo ausente
    padronizar_telas = None
try:
    import padronizar_painel
except ImportError:
    padronizar_painel = None
try:
    import legendas_busca        # aba "Buscar legenda" (antigo projeto legendas); precisa do pacote requests
except ImportError:
    legendas_busca = None

try:
    import tkinter as tk
    from tkinter import filedialog, messagebox, ttk
except ImportError:  # permite importar a logica sem interface (testes)
    tk = None

VERSAO = '2026.12.17-a (Controle de series: painel, calendario, Jellyfin, legendas Legendas.net/SubDL, busca de legenda)'   # aparece no titulo da janela: confira para saber o que esta rodando
EXTENSOES = {'.mkv', '.mp4', '.avi', '.srt', '.ass', '.sub', '.idx'}
MINUSCULAS = {'a', 'an', 'and', 'as', 'at', 'but', 'by', 'de', 'do', 'da', 'das', 'dos', 'e',
              'for', 'in', 'of', 'on', 'or', 'the', 'to', 'with'}
PADRAO = re.compile(r'^(.*?)[ ._-]+[sS](\d{1,2})[eE](\d{2,3})(?:[ ._\[(-].*)?$')  # ignora lixo apos o episodio

PARCIAIS = ('.part', '.parts', '.!qb', '.crdownload', '.tmp', '.aria2', '.ut!', '.bc!')
JANELA_PADRAO = 180   # segundos sem alteracao para considerar o arquivo pronto (configuravel)


# ------------------------------------------------------------------ logica
PASTA_FERRAMENTAS = '_Organizador'
LEGENDAS = {'.srt', '.ass', '.sub', '.idx'}


# o projeto se chama Controle de Series (pasta controle-series); a pasta antiga padronizar-series continua valendo ate ser renomeada
PROJETOS_PADRAO = (r'C:\Projetos\controle-series', r'C:\Projetos\padronizar-series')


def _organizador_padrao():
    """_Organizador do projeto: o que ja existe (controle-series primeiro); senao a primeira pasta de projeto que existir."""
    for p in PROJETOS_PADRAO:
        if os.path.isdir(os.path.join(p, '_Organizador')):
            return os.path.join(p, '_Organizador')
    for p in PROJETOS_PADRAO:
        if os.path.isdir(p):
            return os.path.join(p, '_Organizador')
    return PROJETOS_PADRAO[0] + '\\_Organizador'


ORGANIZADOR_PADRAO = _organizador_padrao()


def dir_cfg(pasta):
    """Pasta onde ficam configuracoes, logs e backups (_Organizador). Ordem:
    1) variavel ORGANIZADOR_PASTA (ambiente ou .env);
    2) a pasta _Organizador do projeto, em C:/Projetos/controle-series (ou padronizar-series, o nome antigo), se existir;
    3) a pasta _Organizador dentro da pasta das series (como era antes)."""
    cand = os.environ.get('ORGANIZADOR_PASTA')
    if not cand:
        base = os.path.dirname(sys.executable if getattr(sys, 'frozen', False) else os.path.abspath(sys.argv[0]))
        for d in (base, os.path.dirname(base)):
            cand = cand or ler_env(os.path.join(d, '.env')).get('ORGANIZADOR_PASTA')
        cand = cand or env_embutido().get('ORGANIZADOR_PASTA')
    if cand:
        return os.path.abspath(cand)
    padrao = _organizador_padrao()
    if os.path.isdir(os.path.dirname(padrao)):
        return padrao
    return os.path.join(pasta, PASTA_FERRAMENTAS)


def migrar_organizador(pasta):
    """Traz para a pasta atual do _Organizador o que ainda estiver em a pasta _Organizador antiga, dentro das series (move, sem
    sobrescrever nada: se o destino ja tem o arquivo, o antigo fica la). Devolve quantos itens foram movidos."""
    antigo, novo = os.path.join(pasta, PASTA_FERRAMENTAS), dir_cfg(pasta)
    if os.path.normcase(os.path.abspath(antigo)) == os.path.normcase(os.path.abspath(novo)) or not os.path.isdir(antigo):
        return 0
    os.makedirs(novo, exist_ok=True)
    n = 0
    for nome in os.listdir(antigo):
        o, d = os.path.join(antigo, nome), os.path.join(novo, nome)
        try:
            if os.path.isdir(o) and os.path.isdir(d):          # backups etc.: junta sem sobrescrever
                for sub in os.listdir(o):
                    if not os.path.exists(os.path.join(d, sub)):
                        shutil.move(os.path.join(o, sub), os.path.join(d, sub))
                        n += 1
                try:
                    os.rmdir(o)
                except OSError:
                    pass
            elif not os.path.exists(d):
                shutil.move(o, d)
                n += 1
        except OSError:
            pass
    try:
        os.rmdir(antigo)                                         # so some se ficou vazia
    except OSError:
        pass
    return n


def organizar_pasta(pasta):
    """Tira da raiz os arquivos do programa que nao sao series: configuracoes e logs vao para
    _Organizador; backups (.bak) e o script antigo (.ps1) vao para _Organizador\\backups.
    Nada e apagado nem sobrescrito. Devolve a lista de arquivos movidos."""
    destino_cfg = dir_cfg(pasta)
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


def banco(pasta):
    """Caminho do banco (padronizar.db) na pasta _Organizador."""
    return pdb.caminho_banco(dir_cfg(pasta))


def garantir_config(pasta):
    """Cria o banco/tabelas e, na primeira vez, importa os arquivos antigos. Devolve o resumo da importacao (ou None)."""
    return pdb.iniciar(banco(pasta), dir_cfg(pasta))


def ler_config(pasta, tabela):
    """{chave em minusculas: valor} da tabela config/grupos/excecoes/ultimos_vistos do banco."""
    garantir_config(pasta)
    return pdb.ler_dict(banco(pasta), tabela)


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
    cfg = ler_config(pasta, 'config')

    def num(chave, padrao):
        try:
            return max(0, int(cfg.get(chave, padrao)))
        except ValueError:
            return padrao
    return num('segundos_estavel', JANELA_PADRAO), num('segundos_estavel_legenda', 10)


def pasta_por_serie(pasta):
    cfg = ler_config(pasta, 'config')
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
    excecoes = ler_config(pasta, 'excecoes')
    grupos = ler_config(pasta, 'grupos')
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
    """Renomeia/move os itens com status OK, gravando cada um na tabela renomeacoes (backup dos nomes originais)."""
    garantir_config(pasta)
    db = banco(pasta)
    feitos, erros = 0, []
    janela = (0, 0) if forcar else ler_janela(pasta)
    for it in itens:
        if it['status'] != 'OK':
            continue
        origem = os.path.join(pasta, it['original'])
        destino = os.path.join(pasta, it['novo'])
        if baixando(origem, janela):          # confere de novo na hora de mover
            continue
        rid = pdb.registrar_renomeacao(db, it['original'], it['novo'])   # grava ANTES de mover
        try:
            os.makedirs(os.path.dirname(destino), exist_ok=True)
            if os.path.dirname(it['novo']) == os.path.dirname(it['original']) and it['original'] != it['novo']:   # so troca de maiuscula/minuscula na mesma pasta
                tmp = destino + '.tmp'
                os.rename(origem, tmp)
                os.rename(tmp, destino)
            else:
                shutil.move(origem, destino)
            feitos += 1
        except OSError as e:
            pdb.apagar_renomeacao(db, rid)    # nao moveu: nao fica no historico
            erros.append(f"{it['original']}: {e}")
    return feitos, erros


def desfazer(pasta):
    garantir_config(pasta)
    db = banco(pasta)
    linhas = pdb.renomeacoes_pendentes(db)    # da mais recente para a mais antiga
    if not linhas:
        return 0, ['Nao ha log para desfazer.']
    feitos, erros = 0, []
    for l in linhas:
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
        pdb.marcar_desfeitas(db, [l['id'] for l in linhas])
    return feitos, erros


def registrar_sem_grupo(pasta, series):
    """Acrescenta ao banco (tabela grupos), como comentada (valor ???), cada serie que ainda nao esta la.
    Devolve as que foram adicionadas."""
    garantir_config(pasta)
    return pdb.acrescentar_comentadas(banco(pasta), 'grupos', series)


def ler_historico(pasta, limite=300):
    """Ultimos renomeios/movimentos registrados (mais recentes primeiro): dicts Data/Original/Novo."""
    try:
        garantir_config(pasta)
        return pdb.renomeacoes_pendentes(banco(pasta), limite)
    except Exception:
        return []


# ------------------------------------------------- biblioteca (para assistir)
def listar_biblioteca(pasta):
    """Episodios que ja estao nas pastas dos grupos (Eu / Eu e Esposa...), um item por episodio.
    Cada item: serie, grupo, temporada, episodio, arquivos (video + legendas), baixando (motivo ou None)."""
    excecoes = ler_config(pasta, 'excecoes')
    grupos = ler_config(pasta, 'grupos')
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
                                            'episodio': int(m.group(3)), 'arquivos': [], 'baixando': None,
                                            'tem_video': False})
                caminho = os.path.join(raiz, nome)
                it['arquivos'].append(caminho)
                if ext in ('.mkv', '.mp4', '.avi'):
                    it['tem_video'] = True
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


def env_embutido():
    """.env embutido no .exe (gerar_exes.ps1 -SemEnv): fica na pasta temporaria do PyInstaller. Vazio fora do .exe.
    Tem a MENOR prioridade: um .env ao lado do .exe ou em C:\\Projetos vale mais."""
    base = getattr(sys, '_MEIPASS', None)
    return ler_env(os.path.join(base, '.env')) if base else {}


def env_dicts(pasta):
    """.env candidatos (pasta do programa, a de cima, a pasta das series) para ler as credenciais."""
    base = os.path.dirname(sys.executable if getattr(sys, 'frozen', False) else os.path.abspath(sys.argv[0]))
    vistos, saida = set(), []
    projetos = os.path.dirname(os.path.dirname(dir_cfg(pasta)))     # C:\\Projetos (pai do projeto; la fica o .env geral)
    for d in (base, os.path.dirname(base), pasta, os.path.dirname(pasta), projetos, os.path.dirname(_organizador_padrao().rstrip('\\'))):
        d = os.path.normcase(os.path.abspath(d))
        if d not in vistos:
            vistos.add(d)
            saida.append(ler_env(os.path.join(d, '.env')))
    saida.append(env_embutido())
    return saida


ULT_VISTO = re.compile(r'[sS](\d{1,2})[eE](\d{1,3})')


def ler_ultimos_vistos(pasta, eps):
    """{serie em minusculas: {nome, s, e, origem}}: o ultimo episodio visto de cada serie.
    Fontes (vale o maior): tabela ultimos_vistos (informado), tabela assistidas (marcadas como Assistida) e,
    se nada disso existir, a biblioteca (o episodio anterior ao primeiro que ainda esta nas pastas = estimado)."""
    excecoes = ler_config(pasta, 'excecoes')
    res = {}

    def por(nome, t, e, origem):
        k = nome.lower()
        atual = res.get(k)
        if not atual or (t, e) > (atual['s'], atual['e']):
            res[k] = {'nome': nome, 's': t, 'e': e, 'origem': origem}

    for k, v in ler_config(pasta, 'ultimos_vistos').items():
        m = ULT_VISTO.search(v)
        if m and (int(m.group(1)), int(m.group(2))) != (0, 0):
            por(formatar_serie(k, excecoes), int(m.group(1)), int(m.group(2)), 'informado')
    try:
        for serie, temp, ep in pdb.assistidas(banco(pasta)):
            try:
                por(serie, int(temp), int(ep), 'assistido')
            except (TypeError, ValueError):
                pass
    except Exception:
        pass
    primeiros = {}
    for e in eps:
        k = e['serie'].lower()
        if k not in primeiros or (e['temporada'], e['episodio']) < primeiros[k][1:]:
            primeiros[k] = (e['serie'], e['temporada'], e['episodio'])
    for k, (nome, t, ep) in primeiros.items():
        if k not in res and ep > 1:
            res[k] = {'nome': nome, 's': t, 'e': ep - 1, 'origem': 'estimado'}
    # grafias diferentes da mesma serie ("Chicago P.D." / "Chicago Pd"): todas passam a valer o maior ultimo visto
    grupos = {}
    for k, v in res.items():
        grupos.setdefault(chave_nome(k), []).append(k)
    for ks in grupos.values():
        if len(ks) > 1:
            melhor = max((res[k] for k in ks), key=lambda v: (v['s'], v['e'], v['origem'] != 'estimado'))
            for k in ks:
                if (res[k]['s'], res[k]['e']) < (melhor['s'], melhor['e']):
                    res[k] = dict(res[k], s=melhor['s'], e=melhor['e'], origem=melhor['origem'])
    return res


def chave_nome(nome):
    """Nome sem acento, pontuacao nem espacos: 'Chicago P.D.' = 'Chicago Pd' (o ano continua diferenciando series)."""
    t = unicodedata.normalize('NFKD', nome or '').encode('ascii', 'ignore').decode().lower()
    return re.sub(r'[^a-z0-9]+', '', t)       # o ano fica: 'Robin Hood' e 'Robin Hood (2025)' sao series diferentes


def garantir_ultimos_vistos(pasta, nomes):
    """Acrescenta ao banco, como comentada (S00E00), cada serie que ainda nao esta em ultimos_vistos."""
    garantir_config(pasta)
    pdb.acrescentar_comentadas(banco(pasta), 'ultimos_vistos', nomes)


def todas_series(pasta, eps):
    """{nome em minusculas: (nome, grupo)} das series dos grupos (tabela grupos) mais as que estao nas pastas."""
    excecoes = ler_config(pasta, 'excecoes')
    grupos = ler_config(pasta, 'grupos')
    series = {}
    for nome, g in grupos.items():
        if nome_seguro(g):
            nome_fmt = formatar_serie(nome, excecoes)
            series[nome_fmt.lower()] = (nome_fmt, nome_seguro(g))
    for e in eps:
        series[e['serie'].lower()] = (e['serie'], e['grupo'])
    return series


def ler_ignoradas(pasta):
    """Series (minusculas) que ficam fora da busca de legendas: status diferente de 'acompanhando' (pausada, abandonada,
    finalizada) e as vistas por streaming (nao tem arquivo para legendar)."""
    try:
        garantir_config(pasta)
        db = banco(pasta)
        fora = {k for k, r in pdb.ler_series_info(db).items() if r['status'] != 'acompanhando'}
        fora |= {x.strip().lower() for x in (pdb.ler_dict(db, 'config').get('series_streaming') or '').split('|') if x.strip()}
        return fora
    except Exception:
        return set()


def config_sim(pasta, chave, padrao='nao'):
    v = ler_config(pasta, 'config').get(chave, padrao)
    return v.strip().lower() in ('sim', 's', '1', 'true', 'verdadeiro')


def config_num(pasta, chave, padrao):
    try:
        return max(0, int(ler_config(pasta, 'config').get(chave, padrao)))
    except ValueError:
        return padrao


def registrar_erro(pasta, nome, texto):
    try:
        with open(os.path.join(dir_cfg(pasta), 'legendas_erros.log'), 'a', encoding='utf-8') as f:
            f.write(f"{datetime.now():%Y-%m-%d %H:%M:%S} {nome}\n{texto}\n")
    except OSError:
        pass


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


EXT_VIDEO = {'.mkv', '.mp4', '.avi', '.m4v', '.mov', '.wmv', '.flv', '.webm', '.ts', '.m2ts', '.mpg', '.mpeg'}


def pasta_tem_video(d):
    """True se ainda existe algum video (episodio) na pasta ou em subpastas."""
    for _raiz, _subs, arqs in os.walk(d):
        if any(os.path.splitext(a)[1].lower() in EXT_VIDEO for a in arqs):
            return True
    return False


def apagar_pasta_serie(d, lixeira=True):
    """Apaga a pasta da serie quando nao sobrou NENHUM video nela (o ultimo episodio foi assistido): leva tudo o que restar
    (imagens, .nfo, legendas soltas, qualquer arquivo) para a Lixeira, como os episodios. Se ainda houver um video, a pasta fica.
    Devolve True se a pasta saiu."""
    if not os.path.isdir(d):
        return False
    try:
        os.rmdir(d)
        return True
    except OSError:
        pass
    if pasta_tem_video(d):
        return False
    try:
        if lixeira:
            return enviar_para_lixeira(d)
        shutil.rmtree(d)
        return True
    except OSError:
        return False


def remover_episodio(pasta, ep, lixeira=True, data=None):
    """Remove o video e as legendas do episodio (Lixeira ou exclusao definitiva), grava na tabela assistidas
    (com `data`, se o Jellyfin disse quando foi visto; senao, agora) e apaga a pasta da serie se ficar vazia.
    Devolve (removidos, erros)."""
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
        try:
            garantir_config(pasta)
            pdb.registrar_assistidas(banco(pasta), ep['serie'], ep['temporada'], ep['episodio'],
                                     [(os.path.relpath(c, pasta), 'Lixeira' if lixeira else 'Excluido') for c in removidos], data)
        except Exception:
            pass
        for c in removidos:                        # pasta da serie sem nenhum video (so sobras: imagens, .nfo...) some (a do grupo fica)
            d = os.path.dirname(c)
            if os.path.normcase(os.path.dirname(d)) == os.path.normcase(os.path.join(pasta, ep['grupo'])):
                apagar_pasta_serie(d, lixeira)
    return removidos, erros


def remover_arquivos(pasta, caminhos, lixeira=True):
    """Remove arquivos soltos (duplicados, ja vistos) sem registrar como assistidos. Devolve (removidos, erros).
    A pasta da serie some se ficar vazia; a do grupo nunca."""
    removidos, erros = [], []
    grupos = {os.path.normcase(os.path.join(pasta, nome_seguro(g))) for g in ler_config(pasta, 'grupos').values() if nome_seguro(g)}
    for caminho in caminhos:
        try:
            if lixeira:
                if not enviar_para_lixeira(caminho):
                    raise OSError('nao foi possivel enviar para a Lixeira')
            else:
                os.remove(caminho)
            removidos.append(caminho)
        except OSError as e:
            erros.append(f'{os.path.basename(caminho)}: {e}')
    for c in removidos:
        d = os.path.dirname(c)
        if os.path.normcase(os.path.dirname(d)) in grupos:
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
        self.fila_app = queue.Queue()        # mensagens das tarefas em segundo plano (Jellyfin, legendas automaticas)
        self._rescan_ultimo = 0.0
        self._leg_auto_ultimo = 0.0
        self._leg_auto_ocupado = False
        self._jf_auto_ultimo = 0.0
        self._alertas = 0
        self.title(f'Controle de series  -  versao {VERSAO}')
        try:
            import padronizar_tema                    # import aqui: o modo sem janela (--agente/--bot) nao precisa
            padronizar_tema.aplicar(self)
        except Exception as e:                        # se o tema falhar, abre com o visual padrao
            print('Tema nao aplicado:', e)
        self.aplicar_icone()
        self.bind_all('<Control-w>', self._fechar_janela)
        self.bind_all('<Control-W>', self._fechar_janela)
        self.bind_all('<Control-f>', self.abrir_busca)
        self.bind_all('<Control-F>', self.abrir_busca)
        self.geometry('980x680')
        self.minsize(760, 520)

        self.abas = ttk.Notebook(self)
        self.abas.pack(fill='both', expand=True)
        self.btn_busca = ttk.Button(self, text='Buscar serie (Ctrl+F)', command=self.abrir_busca)
        self.btn_busca.place(relx=1.0, x=-10, y=4, anchor='ne')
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
        self.btn_aplicar = ttk.Button(barra, text='Aplicar', command=self.aplicar_tudo, style='Destaque.TButton')
        self.btn_aplicar.pack(side='left', padx=6)
        ttk.Button(barra, text='Desfazer ultimo lote', command=self.desfazer_tudo).pack(side='left')

        mon = ttk.Frame(aba, padding=(10, 2))
        mon.pack(fill='x')
        self.var_mon = tk.BooleanVar(value=True)      # monitorar a pasta fica ligado ao abrir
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
        self.tree.tag_configure('alerta', foreground=cores.LARANJA, font=cores.NEGRITO)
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
        self.tree_hist.tag_configure('ok', foreground=cores.AZUL)
        paineis.add(quadro2, weight=2)

        self.var_msg = tk.StringVar()
        ttk.Label(aba, textvariable=self.var_msg, anchor='w', padding=(10, 4)).pack(fill='x')

        mod = sys.modules[__name__]
        self.biblioteca = Biblioteca(self.abas, self)
        self.abas.add(self.biblioteca, text='Para assistir')
        self.aba_series = padronizar_painel.AbaSeries(self.abas, self, mod)
        self.abas.add(self.aba_series, text='Series')
        self.aba_streaming = padronizar_painel.AbaStreaming(self.abas, self, mod)
        self.abas.add(self.aba_streaming, text='Streaming')
        self.aba_legendas = AbaLegendas(self.abas, self)
        self.abas.add(self.aba_legendas, text='Legendas')
        if legendas_busca is not None:
            self.aba_busca = legendas_busca.AbaBuscarLegenda(self.abas, self, lambda: env_dicts(self.pasta))
            self.abas.add(self.aba_busca, text='Buscar legenda')
        self.aba_estat = padronizar_painel.AbaEstatisticas(self.abas, self, mod)
        self.abas.add(self.aba_estat, text='Estatisticas')
        self.aba_qualidade = padronizar_painel.AbaQualidade(self.abas, self, mod)
        self.abas.add(self.aba_qualidade, text='Qualidade')
        self.manutencao = padronizar_telas.Manutencao(self.abas, self, mod)
        self.abas.add(self.manutencao, text='Manutencao')
        self.abas.bind('<<NotebookTabChanged>>', self.ao_trocar_aba)
        self.atualizar()
        if self.var_mon.get():                        # primeiro ciclo do monitor so depois do intervalo (ja atualizou agora)
            self._job = self.after(max(5, self.var_seg.get()) * 1000, self.ciclo_monitor)
        try:
            import tema_pj                            # tema claro/escuro com botao no rodape (igual as outras telas)
            tema_pj.instalar(self)
        except Exception as e:
            print('Tema claro/escuro nao aplicado:', e)
        self.after(500, self._drenar_app)
        self.after(3000, self._inicio_painel)
        self._rodada_ocupada = False
        self.after(5000, self._batimento)
        self.after(7000, self._bot_iniciar)

    def _bot_iniciar(self):
        """Atende os comandos do bot do Telegram (/assistir, /visto...) enquanto a janela esta aberta (espera longa: resposta na hora)."""
        if not padronizar_bot:
            return
        pasta, mod = self.pasta, sys.modules[__name__]

        def laco():
            ultimo = None
            while True:
                t0, n = time.time(), 0
                try:
                    if controle_agente and controle_agente.bot_dedicado_ativo(dir_cfg(pasta)):
                        # o processo --bot (bot.ps1) atende o Telegram; aqui so atualiza as abas quando ele marcar algo
                        v = pdb.meta_ler(banco(pasta), 'bot_mudou_em')
                        if ultimo is not None and v and v != ultimo:
                            self.fila_app.put(('bot_mudou',))
                        ultimo = v
                        time.sleep(3)
                        continue
                    ultimo = None
                    n, mudou = padronizar_bot.atender(mod, pasta, env_dicts(pasta), log=lambda t: self.fila_app.put(('msg', t)), espera=15)
                    if mudou:
                        self.fila_app.put(('bot_mudou',))
                except Exception:
                    registrar_erro(pasta, 'bot', traceback.format_exc())
                if not n and time.time() - t0 < 2:
                    time.sleep(2)
        threading.Thread(target=laco, daemon=True).start()

    def _batimento(self):
        """A cada minuto avisa o agente de que a janela esta aberta (ele nao faz nada nessa hora) e, a cada 10 min, a propria
        janela roda as rotinas em segundo plano (avisos do Telegram, resumo, backup, painel, calendario, streaming)."""
        try:
            if controle_agente:
                controle_agente.marcar_janela_ativa(dir_cfg(self.pasta))
                agora = time.time()
                if agora - getattr(self, '_rodada_ultima', 0) >= 600 and not self._rodada_ocupada:
                    self._rodada_ultima = agora
                    self._rodada_ocupada = True
                    pasta = self.pasta

                    def tarefa():
                        try:
                            controle_agente.uma_rodada(sys.modules[__name__], pasta, passos={'jellyfin', 'calendario', 'streaming', 'avisos'},
                                                       log=lambda t: self.fila_app.put(('msg', t)))
                        finally:
                            self._rodada_ocupada = False
                    threading.Thread(target=tarefa, daemon=True).start()
        except Exception:
            registrar_erro(self.pasta, 'batimento', traceback.format_exc())
        self.after(60000, self._batimento)

    def abrir_busca(self, _evento=None):
        """Busca global (Ctrl+F, de qualquer aba ou janela): digite parte do nome; Enter/duplo clique abre a serie na aba Series."""
        atual = getattr(self, '_janela_busca', None)
        try:
            if atual is not None and atual.winfo_exists():
                atual.deiconify()
                atual.lift()
                atual.focus_force()
                return 'break'
        except tk.TclError:
            pass
        try:
            garantir_config(self.pasta)
            db = banco(self.pasta)
            with pdb.conexao(db) as c:
                grupos = [(r['chave'], r['serie'], r['valor']) for r in c.execute(
                    'SELECT chave, serie, valor FROM grupos WHERE ativo = 1 ORDER BY serie COLLATE NOCASE')]
            ultimos, info = pdb.ler_dict(db, 'ultimos_vistos'), pdb.ler_series_info(db)
            streaming = {x.strip().lower() for x in (pdb.ler_dict(db, 'config').get('series_streaming') or '').split('|') if x.strip()}
        except Exception as e:
            messagebox.showerror('Buscar serie', f'Nao consegui ler as series: {e}')
            return 'break'
        base = [(k, n, g, (ultimos.get(k) or '-'), k in streaming, (info.get(k) or {}).get('status') or 'acompanhando')
                for k, n, g in grupos]
        win = tk.Toplevel(self)
        self._janela_busca = win
        win.title('Buscar serie')
        win.transient(self)
        padronizar_painel._posicionar(win, 640, 480)
        try:
            ico = os.path.join(getattr(sys, '_MEIPASS', os.path.dirname(os.path.abspath(__file__))), 'icone.ico')
            if os.path.exists(ico):
                win.iconbitmap(ico)
        except tk.TclError:
            pass
        topo = ttk.Frame(win, padding=(10, 10, 10, 4))
        topo.pack(fill='x')
        ttk.Label(topo, text='Nome da serie:').pack(side='left')
        var = tk.StringVar()
        ent = ttk.Entry(topo, textvariable=var, width=40)
        ent.pack(side='left', padx=6, fill='x', expand=True)
        quadro = ttk.Frame(win, padding=(10, 0))
        quadro.pack(fill='both', expand=True)
        lista = tk.Listbox(quadro, font=('Segoe UI', 10), exportselection=False, activestyle='dotbox')
        sb = ttk.Scrollbar(quadro, orient='vertical', command=lista.yview)
        lista.configure(yscrollcommand=sb.set)
        lista.pack(side='left', fill='both', expand=True)
        sb.pack(side='right', fill='y')
        var_n = tk.StringVar()
        ttk.Label(win, textvariable=var_n, padding=(10, 4)).pack(anchor='w')
        achados = []

        def filtrar(*_):
            alvo = re.sub(r'\W+', '', var.get().lower())
            achados.clear()
            lista.delete(0, 'end')
            for k, n, g, v, st, stt in base:
                if alvo in re.sub(r'\W+', '', n.lower()):
                    achados.append(k)
                    extra = ('  |  streaming' if st else '') + ('' if stt == 'acompanhando' else f'  |  {stt}')
                    lista.insert('end', f'{n}   [{g}]   visto {v}{extra}')
            if achados:
                lista.selection_set(0)
            var_n.set(f'{len(achados)} serie(s).  Enter ou duplo clique abre na aba Series.')

        def abrir(_e=None):
            s = lista.curselection()
            if not s:
                return
            chave = achados[s[0]]
            win.destroy()
            self.abas.select(self.aba_series)
            self.aba_series.recarregar()
            self.aba_series.localizar(chave)

        def mover(d):
            s = lista.curselection()
            i = max(0, min(len(achados) - 1, (s[0] if s else -1) + d))
            lista.selection_clear(0, 'end')
            lista.selection_set(i)
            lista.see(i)
            return 'break'

        var.trace_add('write', filtrar)
        ent.bind('<Return>', abrir)
        ent.bind('<Down>', lambda e: mover(1))
        ent.bind('<Up>', lambda e: mover(-1))
        ent.bind('<Escape>', lambda e: win.destroy())
        lista.bind('<Double-1>', abrir)
        lista.bind('<Return>', abrir)
        botoes = ttk.Frame(win, padding=10)
        botoes.pack(fill='x')
        ttk.Button(botoes, text='Abrir na aba Series', command=abrir).pack(side='left')
        ttk.Button(botoes, text='Fechar', command=win.destroy).pack(side='left', padx=6)
        filtrar()
        ent.focus_set()
        return 'break'

    def _fechar_janela(self, evento):
        """Ctrl+W fecha a janela em foco (dialogo, lista de links etc.); na janela principal, fecha o programa."""
        try:
            top = evento.widget.winfo_toplevel()
            cmd = top.protocol('WM_DELETE_WINDOW')
            if cmd:
                top.tk.call(cmd)
            else:
                top.destroy()
        except tk.TclError:
            pass
        return 'break'

    def ao_trocar_aba(self, _evento=None):
        atual = self.abas.select()           # ao abrir a aba, le a pasta/banco de novo
        for aba, acao in ((self.biblioteca, self.biblioteca.atualizar), (self.aba_series, self.aba_series.recarregar), (self.aba_streaming, self.aba_streaming.recarregar),
                          (self.aba_legendas, self.aba_legendas.atualizar), (self.aba_estat, self.aba_estat.recarregar),
                          (self.aba_qualidade, self.aba_qualidade.recarregar), (self.manutencao, self.manutencao.recarregar)):
            if atual == str(aba):
                acao()
                break

    def _inicio_painel(self):
        """Pouco depois de abrir: calcula os alertas (titulo da janela) e, se o calendario estiver velho, atualiza."""
        try:
            self.aba_series.recarregar()
        except Exception:
            pass

    def definir_alertas(self, n):
        self._alertas = n
        self.title(f'Controle de series  -  versao {VERSAO}' + (f'  -  {n} serie(s) com episodio novo' if n else ''))

    # -- tarefas em segundo plano (Jellyfin, legendas automaticas)
    def _drenar_app(self):
        try:
            while True:
                m = self.fila_app.get_nowait()
                if m[0] == 'msg':
                    self.var_msg.set(m[1])
                elif m[0] == 'bot_mudou':                  # o bot marcou/adicionou algo: atualiza as abas
                    for aba in (getattr(self, 'aba_series', None), getattr(self, 'aba_streaming', None)):
                        try:
                            aba.recarregar()
                        except Exception:
                            pass
                elif m[0] == 'leg_auto':
                    self._leg_auto_ocupado = False
                    _, baixadas, erro, resumo = m
                    fontes = ', '.join(f'{k} {v}' for k, v in (resumo.get('fontes') or {}).items())
                    if erro:
                        texto = f'Legendas automaticas: erro - {erro}'
                    elif baixadas:
                        texto = (f'Legendas automaticas: {len(baixadas)} baixada(s) ({fontes}): ' +
                                 ', '.join(os.path.basename(b) for b in baixadas[:5]))
                    else:
                        texto = 'Legendas automaticas: nenhuma legenda nova (as que ainda nao sairam ficam para a proxima rodada).'
                    if resumo.get('avisos') and not erro:
                        texto += '  Avisos: ' + '; '.join(resumo['avisos'][:3])
                    self.var_msg.set(texto)
                    self.aba_legendas.var_msg.set(texto)
                    if baixadas:
                        self.rescan_jellyfin()
                        self.biblioteca.atualizar()
                        self._avisar_legendas(baixadas)
        except queue.Empty:
            pass
        self.after(500, self._drenar_app)

    def _avisar_legendas(self, baixadas):
        """Telegram: 'legenda baixada' (em segundo plano; sem Telegram configurado, nao faz nada)."""
        if avisos is None:
            return
        pasta = self.pasta

        def tarefa():
            try:
                t = avisos.avisar_legendas(banco(pasta), env_dicts(pasta), baixadas)
                if t:
                    self.fila_app.put(('msg', t))
            except Exception as e:
                self.fila_app.put(('msg', f'Aviso de legenda nao enviado: {e}'))
        threading.Thread(target=tarefa, daemon=True).start()

    def rescan_jellyfin(self):
        """Pede ao Jellyfin para atualizar a biblioteca (segundo plano; no maximo uma vez a cada 20 s)."""
        try:
            if ext is None or not config_sim(self.pasta, 'jellyfin_atualizar', 'sim'):
                return
            cfg = ext.jellyfin_cfg(env_dicts(self.pasta))
        except Exception:
            return
        if not cfg or time.time() - self._rescan_ultimo < 20:
            return
        self._rescan_ultimo = time.time()

        def tarefa():
            try:
                ext.jellyfin_atualizar_biblioteca(cfg)
                self.fila_app.put(('msg', 'Jellyfin avisado para atualizar a biblioteca.'))
            except Exception as e:
                self.fila_app.put(('msg', f'Jellyfin: nao foi possivel atualizar a biblioteca ({e}).'))
        threading.Thread(target=tarefa, daemon=True).start()

    def legenda_automatica(self, manual=False):
        """Procura e baixa, em segundo plano, a legenda dos episodios que estao na pasta sem legenda."""
        if ext is None or self._leg_auto_ocupado:
            return
        envs = env_dicts(self.pasta)
        cred = legendas_serie.credenciais(envs) if legendas_serie else ('', '')
        subdl = ext.subdl_cfg(envs)
        if not (cred[0] and cred[1]) and not subdl:
            self.fila_app.put(('msg', 'Legendas automaticas: defina LEGENDAS_EMAIL e LEGENDAS_SENHA (Legendas.net) ou SUBDL_API_KEY no .env.'))
            return
        garantir_config(self.pasta)
        db = banco(self.pasta)
        eps = listar_biblioteca(self.pasta)
        retry = 0 if manual else config_num(self.pasta, 'legenda_auto_retry_horas', 6)
        cands = ext.candidatos_legenda(eps, ler_ignoradas(self.pasta), pdb.ler_legenda_auto(db), retry)
        if not cands:
            self.fila_app.put(('leg_auto', [], None, {}))
            return
        self._leg_auto_ocupado = True
        self.fila_app.put(('msg', f'Legendas automaticas: procurando {min(len(cands), 10)} de {len(cands)} episodio(s) sem legenda...'))
        threading.Thread(target=self._trab_leg_auto, args=(db, cred, cands, pdb.ler_estado(db), subdl), daemon=True).start()

    def _trab_leg_auto(self, db, cred, cands, estado, subdl):
        resumo = {}
        try:
            cli = legendas_serie.Cliente(*cred) if (legendas_serie and cred[0] and cred[1]) else None
            baixadas, novos = ext.baixar_legendas_auto(db, cli, cands, estado, subdl=subdl, resumo=resumo)
            if novos:
                pdb.gravar_estado(db, novos)
            self.fila_app.put(('leg_auto', baixadas, None, resumo))
        except Exception as e:
            registrar_erro(self.pasta, 'legendas automaticas', traceback.format_exc())
            self.fila_app.put(('leg_auto', [], str(e), resumo))

    def rotinas_automaticas(self):
        """Chamada a cada ciclo do monitor: legendas automaticas e baixa pelo Jellyfin, cada uma no seu intervalo."""
        agora = time.time()
        try:
            if config_sim(self.pasta, 'legenda_automatica') and not self._leg_auto_ocupado and \
                    agora - self._leg_auto_ultimo >= config_num(self.pasta, 'legenda_auto_minutos', 30) * 60:
                self._leg_auto_ultimo = agora
                self.legenda_automatica()
            if config_sim(self.pasta, 'jellyfin_baixa_automatica') and agora - self._jf_auto_ultimo >= 600:
                self._jf_auto_ultimo = agora
                self.biblioteca.sync_jellyfin(auto=True)
        except Exception:
            registrar_erro(self.pasta, 'rotinas automaticas', traceback.format_exc())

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
                msg += '  Adicionada(s) comentada(s) em Manutencao > Grupos: ' + ', '.join(novas) + '.'
        if movidos:
            msg += f'  Organizados em {PASTA_FERRAMENTAS}: {len(movidos)} arquivo(s) do programa.'
        if pdb.resumo_importacao:
            msg += '  Arquivos antigos importados para o banco padronizar.db: ' + \
                   ', '.join(f'{k} {v}' for k, v in pdb.resumo_importacao.items()) + '.'
            pdb.resumo_importacao = None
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
        if feitos:
            self.rescan_jellyfin()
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
        """Editor de texto para grupos / excecoes / ultimos vistos: le do banco e grava de volta no banco."""
        tabela = pdb.ARQUIVO_PARA_TABELA.get(arquivo, arquivo)
        garantir_config(self.pasta)
        db = banco(self.pasta)
        texto = pdb.texto(db, tabela)
        jan = tk.Toplevel(self)
        jan.title(f'{tabela} (banco de dados)')
        jan.geometry('560x420')
        caixa = tk.Text(jan, wrap='none', font=('Consolas', 10), undo=True)
        caixa.insert('1.0', texto)
        caixa.pack(fill='both', expand=True, padx=8, pady=8)

        def salvar():
            pdb.salvar_texto(db, tabela, caixa.get('1.0', 'end-1c') + '\n')   # o anterior fica em backups_texto
            jan.destroy()
            self.atualizar()
        ttk.Button(jan, text='Salvar (guarda backup do anterior no banco)', command=salvar).pack(pady=(0, 8))

    def destino_legenda(self, nome, temporada, episodio):
        """Para a aba Buscar legenda: (pasta, nome sem extensao) onde salvar a legenda se a serie ja esta em C:\\Series.
        Usa o nome do video do episodio, se ele ja estiver la; senao 'Serie SxxExx'. None se a serie nao existe na biblioteca."""
        if ext is None:
            return None
        alvo = ext.norm(nome)
        meus = [e for e in listar_biblioteca(self.pasta) if ext.norm(e['serie']) == alvo]
        if not meus:
            return None
        try:
            t, ep = int(temporada), int(episodio)
        except (TypeError, ValueError):
            t = ep = None

        def videos(e):
            return [a for a in e['arquivos'] if os.path.splitext(a)[1].lower() in ('.mkv', '.mp4', '.avi')]
        for e in meus:                                   # o video desse episodio ja esta la: usa o mesmo nome
            if t is not None and (e['temporada'], e['episodio']) == (t, ep) and videos(e):
                v = videos(e)[0]
                return os.path.dirname(v), os.path.splitext(os.path.basename(v))[0]
        if t is None:
            return None
        for e in meus:                                   # senao, a pasta onde estao os outros episodios da serie
            if videos(e):
                return os.path.dirname(videos(e)[0]), f"{meus[0]['serie']} {ext.se_txt(t, ep)}"
        return None

    def ciclo_monitor(self):
        if getattr(self, '_job', None):          # evita dois ciclos ao ligar/desligar rapido
            self.after_cancel(self._job)
            self._job = None
        if not self.var_mon.get():
            return
        self.atualizar()
        if self.var_auto.get() and any(i['status'] == 'OK' for i in self.itens):
            self.aplicar_tudo(silencioso=True)
        self.rotinas_automaticas()
        self._job = self.after(max(5, self.var_seg.get()) * 1000, self.ciclo_monitor)


class AbaLegendas(ttk.Frame if tk else object):
    """Aba 'Legendas': para cada serie dos grupos, procura no Legendas.net as legendas dos episodios
    SEGUINTES ao ultimo visto (informado na aba Manutencao > Ultimos vistos ou registrado ao marcar 'Assistida').
    Nada para digitar: nome, temporada e episodio saem das pastas e do historico."""
    MAX_CONSULTAS = 15          # consultas por serie (limite da API: 30/min)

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
        self.btn_buscar = ttk.Button(barra, text='Buscar legendas dos proximos episodios', command=self.buscar)
        self.btn_buscar.pack(side='left')
        self.btn_baixar = ttk.Button(barra, text='Baixar selecionadas', command=self.baixar)
        self.btn_baixar.pack(side='left', padx=6)
        self.btn_nome = ttk.Button(barra, text='Copiar nome da legenda', command=self.copiar_nome)
        self.btn_nome.pack(side='left', padx=(0, 6))
        self.btn_parar = ttk.Button(barra, text='Parar', command=lambda: setattr(self, 'parar', True), state='disabled')
        self.btn_parar.pack(side='left', padx=6)
        barra2 = ttk.Frame(self, padding=(10, 0, 10, 4))
        barra2.pack(fill='x')
        self.var_auto = tk.BooleanVar(value=False)
        ttk.Checkbutton(barra2, text='Baixar legendas automaticamente (com o monitor ligado, a cada ciclo configurado)',
                        variable=self.var_auto, command=self.salvar_auto).pack(side='left')
        ttk.Button(barra2, text='Baixar legendas faltando agora', command=lambda: self.app.legenda_automatica(manual=True)).pack(side='left', padx=10)
        ttk.Button(barra2, text='Ajustar sincronia...', command=self.sincronia).pack(side='left')
        self.var_ajusta = tk.BooleanVar(value=True)
        ttk.Checkbutton(barra2, text='Ajustar colunas a janela', variable=self.var_ajusta,
                        command=self.ajustar).pack(side='left', padx=(18, 0))
        ttk.Label(self, text='Para cada serie dos grupos procura o episodio seguinte ao ultimo visto (e os que vierem depois). '
                             'Credenciais: LEGENDAS_EMAIL e LEGENDAS_SENHA no .env.',
                  padding=(10, 0)).pack(fill='x')

        quadro = ttk.Frame(self, padding=(10, 6))
        quadro.pack(fill='both', expand=True)
        cols = (('grupo', 'Grupo', 100), ('serie', 'Serie', 210), ('ep', 'Episodio', 80), ('env', 'Enviada', 85),
                ('rel', 'Versao (release)', 230), ('uploader', 'Legendador', 120), ('sit', 'Situacao', 240))
        self.tree = ttk.Treeview(quadro, columns=[c[0] for c in cols], show='headings', selectmode='extended')
        self._cols_base = {c: w for c, _t, w in cols}
        for c, t, w in cols:
            self.tree.heading(c, text=t)
            self.tree.column(c, width=w, anchor='w')
        sb = ttk.Scrollbar(quadro, orient='vertical', command=self.tree.yview)
        sbx = ttk.Scrollbar(quadro, orient='horizontal', command=self.tree.xview)       # aparece util com o ajuste desligado
        self.tree.configure(yscrollcommand=sb.set, xscrollcommand=sbx.set)
        quadro.rowconfigure(0, weight=1)
        quadro.columnconfigure(0, weight=1)
        self.tree.grid(row=0, column=0, sticky='nsew')
        sb.grid(row=0, column=1, sticky='ns')
        sbx.grid(row=1, column=0, sticky='ew')
        self.tree.bind('<Configure>', lambda e: self.ajustar())
        self.tree.tag_configure('ok', foreground=cores.AZUL)
        self.tree.tag_configure('erro', foreground=cores.LARANJA, font=cores.NEGRITO)
        self.tree.bind('<Double-1>', self.duplo_clique)
        ttk.Label(self, textvariable=self.var_msg, anchor='w', padding=(10, 4)).pack(fill='x')

    def ajustar(self):
        """Colunas ajustadas a janela (caixa marcada) ou nos tamanhos originais (caixa desmarcada; use a barra de rolagem)."""
        if self.var_ajusta.get():
            ajustar_colunas(self.tree)
        else:
            for c, w in self._cols_base.items():
                self.tree.column(c, width=w, stretch=False)

    @staticmethod
    def _nome_limpo(bruto):
        """S.W.A.T.Exiles.S01E08.1080p.WEB.h264-ETHEL(.srt) -> S W A T Exiles S01E08 (sem pontos, so ate o episodio).
        Igual ao botao 'Copiar nome da legenda' do projeto Legendas."""
        nome = re.sub(r'\.(srt|zip|rar|7z)$', '', (bruto or '').strip(), flags=re.I)
        nome = re.sub(r'\s+', ' ', nome.replace('.', ' ')).strip()
        m = re.search(r'\bS\d{1,2}E\d{1,3}(?:E\d{1,3})*\b', nome, flags=re.I)
        return nome[:m.end()] if m else nome

    def copiar_nome(self):
        sel = [i for i in self.tree.selection() if i in self.linhas]
        if not sel:
            self.var_msg.set('Nada para copiar: selecione uma legenda na lista.')
            return
        item = self.linhas[sel[0]]['item']
        bruto = item.get('release_name') or unquote(urlsplit(item.get('path') or '').path.rsplit('/', 1)[-1])
        nome = self._nome_limpo(bruto)
        if not nome:
            self.var_msg.set('A legenda selecionada nao tem nome para copiar.')
            return
        self.clipboard_clear()
        self.clipboard_append(nome)
        self.update()                       # mantem o conteudo na area de transferencia
        self.var_msg.set(f'Nome copiado: {nome}')

    def duplo_clique(self, evento):
        """Duplo clique numa legenda da lista = baixa essa legenda."""
        if self.tree.identify_region(evento.x, evento.y) != 'cell':
            return
        iid = self.tree.identify_row(evento.y)
        if iid in self.linhas:
            self.tree.selection_set(iid)
            self.baixar([iid])

    def atualizar(self):
        """A busca e sob demanda (consulta a internet); aqui so confere a opcao de legendas automaticas."""
        try:
            self.var_auto.set(config_sim(self.app.pasta, 'legenda_automatica'))
        except Exception:
            pass

    def salvar_auto(self):
        try:
            garantir_config(self.app.pasta)
            pdb.gravar_config(banco(self.app.pasta), 'legenda_automatica', 'sim' if self.var_auto.get() else 'nao')
            self.var_msg.set('Legendas automaticas LIGADAS: a cada ciclo do monitor (aba Padronizar) o programa baixa as legendas dos episodios sem legenda.'
                             if self.var_auto.get() else 'Legendas automaticas desligadas.')
        except Exception as e:
            self.var_msg.set(f'Nao salvou: {e}')

    def sincronia(self):
        if padronizar_painel is None:
            self.var_msg.set('Modulo padronizar_painel.py nao encontrado ao lado do programa.')
            return
        padronizar_painel.dialogo_sincronia(self, self.app, sys.modules[__name__])

    # ---- estado (so guarda o codigo TMDB de cada serie, para nao procurar de novo): tabela legendas_estado
    def _ler_estado(self):
        try:
            garantir_config(self.app.pasta)
            return pdb.ler_estado(banco(self.app.pasta))
        except Exception:
            return {}

    def _gravar_estado(self, est):
        try:
            pdb.gravar_estado(banco(self.app.pasta), est)
        except Exception:
            pass

    def _travar(self, ocupado):
        self.ativo = ocupado
        for b in (self.btn_buscar, self.btn_baixar, self.btn_nome):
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

    def _series(self, eps):
        """[(nome, grupo)] das series dos grupos (arquivo de grupos + o que esta nas pastas)."""
        ignoradas = ler_ignoradas(self.app.pasta)       # pausada / abandonada / finalizada ficam de fora
        series = {k: v for k, v in todas_series(self.app.pasta, eps).items() if k not in ignoradas}
        return sorted(series.values(), key=lambda x: x[0].lower())

    # ---- buscar
    def buscar(self):
        if self.ativo:
            return
        cred = self._credenciais()
        if not cred:
            return
        try:
            eps = listar_biblioteca(self.app.pasta)
            garantir_config(self.app.pasta)
            series = self._series(eps)
            garantir_ultimos_vistos(self.app.pasta, [n for n, _ in series])
            ultimos = ler_ultimos_vistos(self.app.pasta, eps)
        except OSError as e:
            self.var_msg.set(f'Erro ao ler a pasta: {e}')
            return
        self.tree.delete(*self.tree.get_children())
        self.linhas = {}
        self._travar(True)
        self.parar = False
        threading.Thread(target=self.trabalho_busca, args=(cred, series, eps, self._ler_estado(), ultimos), daemon=True).start()
        self.after(150, self.drenar)

    def trabalho_busca(self, cred, series, eps, estado, ultimos):
        cli = legendas_serie.Cliente(*cred)
        subdl = ext.subdl_cfg(env_dicts(self.app.pasta)) if ext else None
        por_ep = {(e['serie'].lower(), e['temporada'], e['episodio']): e for e in eps}
        videos = ('.mkv', '.mp4', '.avi')
        db = banco(self.app.pasta)
        chave_tmdb = ext.tmdb_chave(env_dicts(self.app.pasta)) if ext else ''
        try:
            calendario = pdb.ler_calendario(db)
        except Exception:
            calendario = {}
        try:
            for n, (nome, grupo) in enumerate(series, 1):
                if self.parar:
                    break
                ult = ultimos.get(nome.lower())
                if not ult:
                    self.fila.put(('resumo', nome, grupo, 'informe o ultimo episodio visto (aba Manutencao > Ultimos vistos)', 'erro'))
                    continue
                rotulo = f"ultimo visto S{ult['s']:02d}E{ult['e']:02d} ({ult['origem']})"
                self.fila.put(('msg', f'Procurando {n}/{len(series)}: {nome} - {rotulo}'))
                try:
                    est = estado.setdefault(nome.lower(), {})
                    tid = est.get('tmdb') or cli.achar_serie(nome)
                    if tid is None:
                        self.fila.put(('resumo', nome, grupo, 'serie nao encontrada no Legendas.net', 'erro'))
                        continue
                    est['tmdb'] = tid
                    achou, consultas, voltas = 0, 0, 0
                    temp, ep, saltou = ult['s'], ult['e'] + 1, False
                    lim = ext.ultimo_lancado(calendario.get(nome.lower())) if ext else None
                    renovou, ainda_nao = False, None
                    while consultas < self.MAX_CONSULTAS and voltas < 40 and not self.parar:
                        voltas += 1
                        if lim is not None and (temp, ep) > lim:       # episodio que ainda vai ser lancado: nao busca
                            if not renovou and chave_tmdb:             # calendario pode estar velho: confere 1 vez no TMDB
                                renovou = True
                                try:
                                    info = ext.tmdb_info(tid, chave_tmdb)
                                    pdb.gravar_calendario(db, nome, tid, info['situacao'], info['ult'], info['prox'])
                                    lim = ext.ultimo_lancado(pdb.ler_calendario(db).get(nome.lower())) or lim
                                except Exception:
                                    pass
                            if (temp, ep) > lim:
                                ainda_nao = (temp, ep)
                                break
                        ex = por_ep.get((nome.lower(), temp, ep))
                        video = next((a for a in (ex['arquivos'] if ex else [])
                                      if os.path.splitext(a)[1].lower() in videos), None)
                        tem_srt = bool(ex) and any(os.path.splitext(a)[1].lower() in LEGENDAS for a in ex['arquivos'])
                        if tem_srt:                         # legenda ja salva (com ou sem video): segue para o proximo
                            ep += 1
                            continue
                        itens = cli.legendas_do_episodio(tid, temp, ep)
                        consultas += 1
                        if not itens and subdl:             # segunda fonte: SubDL
                            itens = self._itens_subdl(subdl, nome, tid, temp, ep)
                        if itens:
                            achou += 1
                            base = 'video SEM legenda' if video else 'sem o video (baixa na pasta da serie)'
                            itens = sorted(itens, key=lambda i: not self._validada(i))     # validadas primeiro
                            for k, it in enumerate(itens, 1):                              # UMA linha por versao
                                sit = base
                                if it.get('_subdl'):
                                    sit += ' [SubDL]'
                                if self._validada(it):
                                    sit += ' [validada]'
                                if len(itens) > 1:
                                    sit += f' - versao {k}/{len(itens)}'
                                self.fila.put(('linha', dict(serie=nome, grupo=grupo, temporada=temp, episodio=ep,
                                                             item=it, video=video, sit=sit)))
                            ep, saltou = ep + 1, False
                        elif video:                         # tenho o video, a legenda ainda nao saiu: olha o seguinte
                            ep += 1
                        elif saltou:                        # ja tentou a temporada seguinte e nada: acabou
                            break
                        else:                               # fim da temporada? tenta o episodio 1 da proxima
                            temp, ep, saltou = temp + 1, 1, True
                    resto = f' - {ext.se_txt(*ainda_nao)} ainda nao foi lancado' if ainda_nao else ''
                    self.fila.put(('resumo', nome, grupo,
                                   f'{achou} legenda(s) encontrada(s) - {rotulo}{resto}' if achou
                                   else f'nada novo depois do ultimo visto - {rotulo}{resto}', 'ok' if achou else ''))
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
        finally:
            self.fila.put(('fim', 'busca'))

    @staticmethod
    def _validada(item):
        """True se a API marcar a legenda como validada (o nome do campo varia: validated/is_validated/verified...)."""
        for k, v in item.items():
            kk = str(k).lower()
            if ('valid' in kk or 'verif' in kk) and v not in (None, False, 0, '', '0', 'false', 'False'):
                return True
        return False

    @staticmethod
    def _itens_subdl(subdl, nome, tid, temp, ep):
        """Legendas do SubDL no mesmo formato dos itens do Legendas.net (marcadas com _subdl)."""
        try:
            achados = ext.subdl_procurar(subdl, nome, tid, temp, ep)
        except ext.ErroExterno:
            return []
        return [{'release_name': a.get('release_name') or a.get('name') or '', 'uploader': 'SubDL', 'path': a['url'],
                 'url': a['url'], '_subdl': subdl} for a in achados]

    def _log_erro(self, nome, texto):
        try:
            with open(os.path.join(dir_cfg(self.app.pasta), 'legendas_erros.log'), 'a', encoding='utf-8') as f:
                f.write(f"{datetime.now():%Y-%m-%d %H:%M:%S} {nome}\n{texto}\n")
        except OSError:
            pass

    # ---- baixar
    def baixar(self, sel=None):
        if self.ativo:
            return
        if sel is None:
            sel = [i for i in self.tree.selection() if i in self.linhas]
        if not sel:
            self.var_msg.set('Selecione as legendas na lista (Ctrl/Shift para varias).')
            return
        cred = self._credenciais()
        if not cred:
            return
        self._travar(True)
        self.parar = False
        threading.Thread(target=self.trabalho_baixar, args=(cred, sel), daemon=True).start()
        self.after(150, self.drenar)

    def trabalho_baixar(self, cred, sel):
        cli = legendas_serie.Cliente(*cred)
        try:
            baixados = set()                    # varias versoes do mesmo episodio gravam o mesmo .srt: baixa so a primeira
            for iid in sel:
                if self.parar:
                    break
                L = self.linhas[iid]
                chave_ep = (L['serie'].lower(), L['temporada'], L['episodio'])
                if chave_ep in baixados:
                    self.fila.put(('sit', iid, 'ignorada: outra versao deste episodio ja foi baixada (selecione so uma)', ''))
                    continue
                baixados.add(chave_ep)
                if L['video']:
                    destino = os.path.splitext(L['video'])[0] + '.srt'
                else:       # sem video: salva na pasta da serie com o nome padrao; o video, ao chegar, cai junto
                    pasta_dest = os.path.join(self.app.pasta, nome_seguro(L['grupo']))
                    if pasta_por_serie(self.app.pasta):
                        pasta_dest = os.path.join(pasta_dest, nome_seguro(L['serie']))
                    destino = os.path.join(pasta_dest, f"{L['serie']} S{L['temporada']:02d}E{L['episodio']:02d}.srt")
                try:
                    if os.path.exists(destino):         # guarda a antiga antes de trocar
                        bk = os.path.join(dir_cfg(self.app.pasta), 'backups_legendas')
                        os.makedirs(bk, exist_ok=True)
                        shutil.copy2(destino, os.path.join(bk, datetime.now().strftime('%Y%m%d-%H%M%S_') + os.path.basename(destino)))
                    if L['item'].get('_subdl'):
                        ext.subdl_baixar(L['item']['_subdl'], L['item'], destino, (L['temporada'], L['episodio']))
                    else:
                        cli.baixar_srt(L['item'], destino)
                    self.fila.put(('sit', iid, 'baixada: ' + os.path.relpath(destino, self.app.pasta), 'ok'))
                except Exception as ex:
                    self._log_erro(L['serie'], traceback.format_exc())
                    self.fila.put(('sit', iid, f'erro: {ex}', 'erro'))
        finally:
            self.fila.put(('fim', 'baixar'))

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
                    self.tree.insert('', 'end', values=(grupo, nome, '', '', '', '', texto), tags=(tag,) if tag else ())
                elif m[0] == 'linha':
                    L = m[1]
                    iid = self.tree.insert('', 'end', values=(
                        L['grupo'], L['serie'], f"S{L['temporada']:02d}E{L['episodio']:02d}",
                        legendas_serie.data_envio(L['item']), L['item'].get('release_name') or '',
                        L['item'].get('uploader') or '', L['sit']))
                    self.linhas[iid] = L
                elif m[0] == 'sit':
                    _, iid, texto, tag = m
                    if self.tree.exists(iid):
                        self.tree.set(iid, 'sit', texto)
                        self.tree.item(iid, tags=(tag,))
        except queue.Empty:
            pass
        self.ajustar()
        if fim is None:
            self.after(150, self.drenar)
            return
        self._travar(False)
        if fim == 'busca':
            n = len(self.linhas)
            self.var_msg.set(f'{n} legenda(s) encontrada(s) para os proximos episodios.' if n
                             else 'Nenhuma legenda nova depois dos ultimos episodios vistos.')
        else:
            self.var_msg.set('Download concluido. Azul = baixada; laranja (negrito) = nao foi possivel.')
            self.app.biblioteca.atualizar()
            self.app.rescan_jellyfin()


class JanelaLinks(tk.Toplevel if tk else object):
    """Lista dos links (legendas.net) dos episodios: para assistir, atrasados e futuros. Nao usa a internet: le o calendario e o
    codigo TMDB que o programa ja guardou (aba Series > atualizar calendario)."""

    def __init__(self, app, eps):
        super().__init__(app)
        self.title('Links dos episodios')
        self.geometry('1180x560')
        self.app = app
        pasta = app.pasta
        garantir_config(pasta)
        db = banco(pasta)
        ultimos = ler_ultimos_vistos(pasta, eps)
        try:
            jfp = pdb.ler_jf_proximos(db)
        except Exception:
            jfp = []
        self.linhas = ext.listar_links(eps, ultimos, pdb.ler_calendario(db), pdb.ler_estado(db), jfp, pdb.ler_series_info(db))
        self.var_ass, self.var_atr, self.var_fut = tk.BooleanVar(value=True), tk.BooleanVar(value=True), tk.BooleanVar(value=True)
        self.var_busca, self.var_msg = tk.StringVar(), tk.StringVar()
        topo = ttk.Frame(self, padding=(10, 10, 10, 4))
        topo.pack(fill='x')
        for txt, var in (('Para assistir', self.var_ass), ('Atrasados', self.var_atr), ('Futuros', self.var_fut)):
            ttk.Checkbutton(topo, text=txt, variable=var, command=self.mostrar).pack(side='left', padx=(0, 12))
        ttk.Label(topo, text='Buscar:').pack(side='left', padx=(12, 4))
        ttk.Entry(topo, textvariable=self.var_busca, width=24).pack(side='left')
        self.var_busca.trace_add('write', lambda *_: self.mostrar())
        ttk.Label(self, text='Atrasado = ja saiu e nao esta na pasta (nem foi visto).  Futuro = ainda vai sair.  '
                             'Sem links? Abra a aba Series e atualize o calendario.', padding=(10, 0)).pack(anchor='w')
        quadro = ttk.Frame(self, padding=10)
        quadro.pack(fill='both', expand=True)
        cols = (('serie', 'Serie', 200), ('ep', 'Episodio', 80), ('tipo', 'Situacao', 100), ('data', 'Estreia', 90), ('url', 'Link', 600))
        self.arv = ttk.Treeview(quadro, columns=[c[0] for c in cols], show='headings', selectmode='extended')
        for c, t, w in cols:
            self.arv.heading(c, text=t)
            self.arv.column(c, width=w, anchor='w')
        sb = ttk.Scrollbar(quadro, orient='vertical', command=self.arv.yview)
        self.arv.configure(yscrollcommand=sb.set)
        sb.pack(side='right', fill='y')
        self.arv.pack(side='left', fill='both', expand=True)
        self.arv.bind('<Double-1>', lambda e: self.abrir())
        self.arv.bind('<Configure>', lambda e: ajustar_colunas(self.arv))
        self.arv.bind('<Button-3>', self.menu_contexto)           # botao direito: copiar o link da linha
        bt = ttk.Frame(self, padding=(10, 0, 10, 6))
        bt.pack(fill='x')
        ttk.Button(bt, text='Copiar link', command=self.copiar_um).pack(side='left')
        ttk.Button(bt, text='Copiar lista', command=lambda: self.copiar(False)).pack(side='left', padx=(8, 0))
        ttk.Button(bt, text='Copiar so os links', command=lambda: self.copiar(True)).pack(side='left', padx=8)
        ttk.Button(bt, text='Salvar em arquivo...', command=self.salvar).pack(side='left')
        ttk.Button(bt, text='Abrir no navegador', command=self.abrir).pack(side='left', padx=8)
        ttk.Label(self, textvariable=self.var_msg, anchor='w', padding=(10, 2, 10, 8)).pack(fill='x')
        self.itens = {}
        self.mostrar()

    def filtradas(self):
        tipos = {t for t, v in ((ext.TIPO_ASSISTIR, self.var_ass), (ext.TIPO_ATRASADO, self.var_atr), (ext.TIPO_FUTURO, self.var_fut)) if v.get()}
        busca = self.var_busca.get().strip().lower()
        return [r for r in self.linhas if r['tipo'] in tipos and busca in r['serie'].lower()]

    def mostrar(self):
        self.arv.delete(*self.arv.get_children())
        self.itens = {}
        lista = self.filtradas()
        for i, r in enumerate(lista):
            iid = f'l{i}'
            self.itens[iid] = r
            self.arv.insert('', 'end', iid=iid, values=(r['serie'], ext.se_txt(r['t'], r['e']), r['tipo'], r['data'],
                                                         r['url'] or '(sem codigo TMDB)'))
        ajustar_colunas(self.arv)
        sem = sum(1 for r in lista if not r['url'])
        cont = {t: sum(1 for r in lista if r['tipo'] == t) for t in (ext.TIPO_ASSISTIR, ext.TIPO_ATRASADO, ext.TIPO_FUTURO)}
        self.var_msg.set(f"{len(lista)} episodio(s): {cont[ext.TIPO_ASSISTIR]} para assistir, {cont[ext.TIPO_ATRASADO]} atrasado(s), "
                         f"{cont[ext.TIPO_FUTURO]} futuro(s)." + (f'  {sem} sem codigo TMDB (sem link).' if sem else ''))

    def _alvo(self):
        """Linhas selecionadas; se nada estiver selecionado, todas as que o filtro mostra."""
        sel = [self.itens[i] for i in self.arv.selection() if i in self.itens]
        return sel or [self.itens[i] for i in self.arv.get_children()]

    def copiar_um(self, iid=None):
        """Copia o link de UM episodio: o da linha clicada (botao direito) ou o da primeira selecionada."""
        iid = iid or (self.arv.selection() or [None])[0]
        r = self.itens.get(iid)
        if not r:
            self.var_msg.set('Selecione um episodio na lista para copiar o link.')
            return
        if not r['url']:
            self.var_msg.set(f"{r['serie']} {ext.se_txt(r['t'], r['e'])}: sem codigo TMDB, nao ha link.")
            return
        self.clipboard_clear()
        self.clipboard_append(r['url'])
        self.var_msg.set(f"Link copiado: {r['serie']} {ext.se_txt(r['t'], r['e'])}")

    def menu_contexto(self, ev):
        iid = self.arv.identify_row(ev.y)
        if not iid:
            return
        self.arv.selection_set(iid)
        m = tk.Menu(self, tearoff=0)
        m.add_command(label='Copiar link', command=lambda: self.copiar_um(iid))
        m.add_command(label='Abrir no navegador', command=self.abrir)
        try:
            m.tk_popup(ev.x_root, ev.y_root)
        finally:
            m.grab_release()

    def copiar(self, so_url):
        texto = ext.texto_links(self._alvo(), so_url)
        if not texto:
            self.var_msg.set('Nada para copiar.')
            return
        self.clipboard_clear()
        self.clipboard_append(texto)
        self.var_msg.set(f"{len(texto.splitlines())} linha(s) copiada(s).")

    def salvar(self):
        alvo = self._alvo()
        if not alvo:
            self.var_msg.set('Nada para salvar.')
            return
        destino = filedialog.asksaveasfilename(parent=self, title='Salvar lista de links', defaultextension='.txt',
                                               initialfile=f'links_episodios_{datetime.now():%Y%m%d}.txt',
                                               filetypes=[('Texto', '*.txt'), ('CSV (Excel)', '*.csv')])
        if not destino:
            return
        try:
            if destino.lower().endswith('.csv'):
                import csv
                with open(destino, 'w', newline='', encoding='utf-8-sig') as f:
                    w = csv.writer(f, delimiter=';')
                    w.writerow(['Serie', 'Episodio', 'Situacao', 'Estreia', 'Link'])
                    for r in alvo:
                        w.writerow([r['serie'], ext.se_txt(r['t'], r['e']), r['tipo'], r['data'], r['url']])
            else:
                with open(destino, 'w', encoding='utf-8') as f:
                    f.write(ext.texto_links(alvo) + '\n')
        except OSError as e:
            messagebox.showerror('Salvar', str(e), parent=self)
            return
        self.var_msg.set(f'{len(alvo)} linha(s) salva(s) em {destino}')

    def abrir(self):
        import webbrowser
        sel = [r for r in self._alvo() if r['url']][:10 if not self.arv.selection() else 25]
        if not sel:
            self.var_msg.set('Nenhum link para abrir.')
            return
        if len(sel) > 5 and not messagebox.askyesno('Abrir no navegador', f'Abrir {len(sel)} paginas no navegador?', parent=self):
            return
        for r in sel:
            webbrowser.open(r['url'])


class Biblioteca(ttk.Frame if tk else object):
    """Aba 'Para assistir': um cartao por episodio (nome, temporada, episodio) com a opcao Assistida.
    Ao marcar, o video e a legenda sao removidos da pasta e a lista e atualizada."""
    LARGURA = 330
    POSTER_L = 110                   # largura do poster (px); o arquivo em cache leva esse numero no nome

    def __init__(self, master, app):
        super().__init__(master)
        self.app = app
        self.eps = []
        self.jf_series, self.jf_eps, self.jf_prox, self.jf_nao_idx, self.jf_por_arquivo = {}, {}, {}, set(), {}
        self.streaming = {}
        self.posters, self._imgs = {}, {}
        self._jf_atu_ocupado = False
        self._jf_atu_fila = queue.Queue()
        self.var_andamento = tk.BooleanVar(value=False)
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
        ttk.Button(topo, text='Sincronizar com o Jellyfin', command=self.sync_jellyfin).pack(side='left', padx=(10, 0))
        ttk.Checkbutton(topo, text='So em andamento', variable=self.var_andamento,
                        command=self.desenhar).pack(side='left', padx=(14, 0))
        ttk.Button(topo, text='Listar links...', command=self.listar_links).pack(side='left', padx=(14, 0))
        self.proximos = {}
        self._jf_ocupado = False
        self._jf_fila = queue.Queue()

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
            # legenda salva sem o video (esperando ele chegar) nao vira cartao em 'Para assistir'
            self.eps = [e for e in listar_biblioteca(self.app.pasta) if e['tem_video']]
            self.proximos = ext.proximos_por_serie(self.eps, ler_ultimos_vistos(self.app.pasta, self.eps)) if ext else {}
        except OSError as e:
            self.var_msg.set(f'Erro ao ler a pasta: {e}')
            return
        self.carregar_jf()
        self.montar_abas_grupo()
        self.desenhar()
        self.atualizar_jf()

    # ---- o que o Jellyfin sabe (copia no banco; atualiza em segundo plano a cada 10 min)
    def _pasta_posters(self):
        return os.path.join(dir_cfg(self.app.pasta), 'posters')

    def carregar_jf(self):
        """Le do banco a ultima copia do Jellyfin (poster, favorita, em andamento, proximos...). Nao faz rede."""
        try:
            garantir_config(self.app.pasta)
            db = banco(self.app.pasta)
            ck = ext.chave_serie
            self.jf_series = {ck(r['serie']): r for r in pdb.ler_jf_series(db).values()}
            self.jf_eps = {f"{ck(r['serie'])}|{r['temporada']}|{r['episodio']}": r for r in pdb.ler_jf_episodios(db).values()}
            self.jf_por_arquivo = {(r.get('arquivo') or '').lower(): r for r in self.jf_eps.values() if r.get('arquivo')}
            prox = {}
            for p in pdb.ler_jf_proximos(db):
                prox.setdefault(ck(p['serie']), p)
            self.jf_prox = prox
            self.streaming = pdb.ler_streaming(db)
        except Exception:
            self.jf_series, self.jf_eps, self.jf_prox, self.jf_por_arquivo, self.streaming = {}, {}, {}, {}, {}
        self.posters = {}
        for k, sr in self.jf_series.items():
            if sr.get('jf_id') and sr.get('poster_tag'):
                arq = os.path.join(self._pasta_posters(), f"{sr['jf_id']}_{sr['poster_tag']}_{self.POSTER_L}.png")
                if os.path.exists(arq):
                    self.posters[k] = arq
        self.jf_nao_idx = ext.jf_nao_indexados(self.eps, self.jf_eps) if ext else set()

    def _gravar_snapshot(self, cfg, com_posters):
        """Busca no Jellyfin e grava no banco (roda em segundo plano). Devolve o texto sobre a varredura da biblioteca."""
        snap = ext.jellyfin_snapshot(cfg)
        db = banco(self.app.pasta)
        pdb.gravar_jf(db, snap['series'], snap['episodios'], snap['proximos'])
        ext.calendario_do_jellyfin(db, snap['proximos'])
        pdb.corrigir_datas_assistidas(db, ext.datas_reais_vistos(pdb.ler_jf_episodios(db)))
        if com_posters:
            ext.jellyfin_posters(cfg, snap['series'], self._pasta_posters(), self.POSTER_L)
        return snap['scan']

    def atualizar_jf(self, forcar=False):
        if ext is None or self._jf_atu_ocupado:
            return
        cfg = ext.jellyfin_cfg(env_dicts(self.app.pasta))
        if not cfg or not cfg.get('usuario'):
            return
        if not forcar:
            ult = pdb.jf_atualizado_em(banco(self.app.pasta))
            try:
                if ult and (datetime.now() - datetime.strptime(ult, '%Y-%m-%dT%H:%M:%S')).total_seconds() < 600:
                    return
            except ValueError:
                pass
        self._jf_atu_ocupado = True

        def trabalho():
            try:
                self._jf_atu_fila.put(('ok', self._gravar_snapshot(cfg, True)))
            except Exception as e:
                self._jf_atu_fila.put(('erro', str(e)))
        threading.Thread(target=trabalho, daemon=True).start()
        self.after(400, self._esperar_atu_jf)

    def _esperar_atu_jf(self):
        try:
            tipo, dado = self._jf_atu_fila.get_nowait()
        except queue.Empty:
            self.after(400, self._esperar_atu_jf)
            return
        self._jf_atu_ocupado = False
        if tipo == 'ok':
            self.carregar_jf()
            self.desenhar()
            if dado:
                self.var_msg.set(dado + '.  ' + self.var_msg.get())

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
        if self.var_andamento.get():
            lista = [e for e in lista if self._em_andamento(e)]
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

    def listar_links(self):
        """Janela com os links dos episodios para assistir, atrasados e futuros."""
        if ext is None:
            return
        try:
            eps = [e for e in listar_biblioteca(self.app.pasta)]
        except OSError as e:
            self.var_msg.set(f'Erro ao ler a pasta: {e}')
            return
        JanelaLinks(self.app, eps)

    def _jf_ep(self, ep):
        j = self.jf_eps.get(f"{ext.chave_serie(ep['serie'])}|{ep['temporada']}|{ep['episodio']}")
        if j is None:                                            # nome da serie diferente no Jellyfin: acha pelo nome do arquivo
            for a in ep['arquivos']:
                j = self.jf_por_arquivo.get(os.path.basename(a).lower())
                if j:
                    break
        return j

    def _em_andamento(self, ep):
        j = self._jf_ep(ep)
        return bool(j and (j.get('posicao_seg') or 0) > 30 and not j.get('visto'))

    def _poster(self, serie):
        arq = self.posters.get(ext.chave_serie(serie))
        if not arq:
            return None
        if arq not in self._imgs:
            try:
                self._imgs[arq] = tk.PhotoImage(file=arq)
            except tk.TclError:
                return None
        return self._imgs[arq]

    def quantitativos(self):
        """'Eu: N episodios (S series)  |  Eu e Esposa: ...' - de todos os episodios, sem considerar a busca."""
        cont = contar_por_grupo(self.eps)
        nomes = sorted(cont, key=lambda n: (n.lower() != 'eu', n.lower() != 'eu e esposa', n.lower()))
        partes = [f"{g}: {cont[g][0]}" for g in nomes]
        return '   |   '.join(partes + [f'Total: {len(self.eps)}']) if partes else 'Nenhum episodio nos grupos.'

    def cartao(self, ep):
        eh_proximo = self.proximos.get(ep['serie'].lower()) == (ep['temporada'], ep['episodio'])
        c = ttk.Frame(self.area, relief='solid', borderwidth=3 if eh_proximo else 1, padding=10)
        img = self._poster(ep['serie'])
        txt_col = 0
        if img is not None:
            tk.Label(c, image=img, borderwidth=0).grid(row=0, column=0, sticky='n', padx=(0, 10))
            txt_col = 1
        corpo = ttk.Frame(c)
        corpo.grid(row=0, column=txt_col, sticky='nw')
        larg = self.LARGURA - 24 - (self.POSTER_L + 10 if img is not None else 0)
        j = self._jf_ep(ep)
        sr = self.jf_series.get(ext.chave_serie(ep['serie'])) or (self.jf_series.get(ext.chave_serie(j['serie'])) if j else None) or {}
        titulo = ('\u2665 ' if sr.get('favorita') else '') + ep['serie']          # coracao = favorita no Jellyfin
        ttk.Label(corpo, text=titulo, font=('Segoe UI', 11, 'bold'), wraplength=larg, justify='left').pack(anchor='w')
        info = [x for x in (str(sr['ano']) if sr.get('ano') else '', {'Continuing': 'em exibicao', 'Ended': 'encerrada'}.get(sr.get('situacao') or '', ''),
                            f"nota {sr['nota']:.1f}" if sr.get('nota') else '') if x]
        if info:
            ttk.Label(corpo, text='  ·  '.join(info), foreground=cores.CINZA_TEXTO, wraplength=larg).pack(anchor='w')
        ttk.Label(corpo, text=f"Temporada {ep['temporada']}  ·  Episodio {ep['episodio']}").pack(anchor='w', pady=(4, 2))
        if eh_proximo:
            ttk.Label(corpo, text='>> PROXIMO A ASSISTIR', foreground=cores.AZUL, font=('Segoe UI', 9, 'bold')).pack(anchor='w', pady=(0, 2))
        det = ext.jf_detalhe_episodio(j) if ext else ''
        if det:
            ttk.Label(corpo, text=det, font=('Segoe UI', 9, 'bold'), wraplength=larg).pack(anchor='w')
        if (ext.chave_serie(ep['serie']), ep['temporada'], ep['episodio']) in self.jf_nao_idx and j is None:
            ttk.Label(corpo, text='! Jellyfin ainda nao indexou este episodio', wraplength=larg).pack(anchor='w')
        elif j is not None:
            ttk.Label(corpo, text='Jellyfin: legenda ' + (j['legendas'] if j.get('legendas') else 'nao encontrada'),
                      foreground=cores.CINZA_TEXTO, wraplength=larg).pack(anchor='w')
        onde = ext.provedores_curtos((self.streaming.get(ep['serie'].lower()) or {}).get('provedores') or '', 4) if eh_proximo else ''
        if onde:
            ttk.Label(corpo, text='Onde assistir: ' + onde, foreground=cores.CINZA_TEXTO, wraplength=larg).pack(anchor='w')
        if eh_proximo:
            pr = self.jf_prox.get(ext.chave_serie(ep['serie']))
            if pr and pr.get('estreia'):
                try:
                    dt = datetime.strptime(pr['estreia'], '%Y-%m-%d').strftime('%d/%m')
                except ValueError:
                    dt = pr['estreia']
                ttk.Label(corpo, text=f"Proximo a sair: {ext.se_txt(pr['temporada'], pr['episodio'])} em {dt}",
                          foreground=cores.CINZA_TEXTO, wraplength=larg).pack(anchor='w')
        var = tk.BooleanVar(value=False)
        txt = 'Assistida' if not ep['baixando'] else f"Baixando ({ep['baixando']})"
        cb = ttk.Checkbutton(corpo, text=txt, variable=var, command=lambda: self.marcar(ep, var))
        if ep['baixando']:
            cb.state(['disabled'])
        cb.pack(anchor='w', pady=(6, 0))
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
        if removidos:
            self._pos_assistida([ep], jellyfin=True)
        self.atualizar()
        resumo = f"{ep['serie']} T{ep['temporada']:02d}E{ep['episodio']:02d}: {len(removidos)} arquivo(s) removido(s)."
        self.var_msg.set(resumo + '  ' + self.var_msg.get())
        if erros:
            messagebox.showwarning('Alguns arquivos nao foram removidos', '\n'.join(erros))


    def _pos_assistida(self, lista, jellyfin):
        """Depois de marcar "Assistida" (em segundo plano): marca como visto no Jellyfin (so quando a marcacao nasceu AQUI)."""
        if ext is None:
            return
        pasta, envs = self.app.pasta, env_dicts(self.app.pasta)
        jf = ext.jellyfin_cfg(envs) if jellyfin and config_sim(pasta, 'jellyfin_marcar_visto', 'sim') else None
        if not (jf and jf.get('usuario')):
            return
        ids = {tuple(k.rsplit('|', 2)[:1]) + tuple(int(x) for x in k.rsplit('|', 2)[1:]): r.get('jf_id')
               for k, r in self.jf_eps.items() if r.get('jf_id')}
        itens = [(e['serie'], e['temporada'], e['episodio'], e.get('grupo')) for e in lista]
        fila = self.app.fila_app

        def tarefa():
            msgs = []
            try:
                if jf and jf.get('usuario'):
                    for serie, t, e, grupo in itens:
                        usuarios = [jf['usuario']] + ([jf['esposa']] if grupo == 'Eu e Esposa' and jf.get('esposa') else [])
                        _ok, erros = ext.jellyfin_marcar_visto(jf, serie, t, e, usuarios, ids)
                        if erros:
                            msgs.append('Jellyfin: ' + '; '.join(erros))
            except Exception as e:
                msgs.append(f'Jellyfin: {e}')
            if msgs:
                fila.put(('msg', '  '.join(m for m in msgs if m)))
        threading.Thread(target=tarefa, daemon=True).start()

    # ---- Jellyfin: o que ele ja marcou como visto vira "Assistida" aqui
    def sync_jellyfin(self, auto=False):
        if ext is None:
            return
        cfg = ext.jellyfin_cfg(env_dicts(self.app.pasta))
        if not cfg:
            if not auto:
                self.var_msg.set('Defina JELLYFIN_URL, JELLYFIN_API_KEY e JELLYFIN_USUARIO no .env para sincronizar.')
            return
        if self._jf_ocupado:
            return
        self._jf_ocupado = True
        if not auto:
            self.var_msg.set('Consultando o Jellyfin...')
        threading.Thread(target=self._trabalho_jf, args=(cfg,), daemon=True).start()
        self.after(300, lambda: self._esperar_jf(auto))

    def _trabalho_jf(self, cfg):
        try:
            vistos = ext.jellyfin_vistos(cfg)
            try:
                self._gravar_snapshot(cfg, False)       # datas reais, em andamento etc. (nao trava a sincronizacao)
            except Exception:
                pass
            self._jf_fila.put(('ok', vistos))
        except Exception as e:
            self._jf_fila.put(('erro', str(e)))

    def _esperar_jf(self, auto):
        try:
            tipo, dado = self._jf_fila.get_nowait()
        except queue.Empty:
            self.after(300, lambda: self._esperar_jf(auto))
            return
        self._jf_ocupado = False
        if tipo == 'erro':
            if not auto:
                self.var_msg.set(f'Jellyfin: {dado}')
            return
        try:
            eps = [e for e in listar_biblioteca(self.app.pasta) if e['tem_video']]
        except OSError as e:
            self.var_msg.set(f'Erro ao ler a pasta: {e}')
            return
        lista = ext.vistos_no_jellyfin(eps, dado)
        if not lista:
            if not auto:
                self.var_msg.set('Jellyfin: nenhum episodio da pasta foi marcado como visto la.')
            return
        lixeira = True if auto else self.var_lixeira.get()
        if not auto:
            nomes = '\n'.join(f"  - {e['serie']} T{e['temporada']:02d}E{e['episodio']:02d}" for e in lista[:20])
            mais = f'\n  ... e mais {len(lista) - 20}' if len(lista) > 20 else ''
            if not messagebox.askyesno('Sincronizar com o Jellyfin',
                                       f'O Jellyfin marcou {len(lista)} episodio(s) como visto(s):\n{nomes}{mais}\n\n'
                                       f"Marcar como assistidos (video e legenda {'vao para a Lixeira' if lixeira else 'serao EXCLUIDOS DEFINITIVAMENTE'})?"):
                self.var_msg.set('Sincronizacao cancelada.')
                return
        feitos, erros = 0, []
        try:
            datas = {(ext.chave_serie(v['serie']), v['temporada'], v['episodio']): v['ultima_reproducao']
                     for v in pdb.ler_jf_episodios(banco(self.app.pasta)).values() if v.get('visto') and v.get('ultima_reproducao')}
        except Exception:
            datas = {}
        for ep in lista:
            rem, er = remover_episodio(self.app.pasta, ep, lixeira,
                                       datas.get((ext.chave_serie(ep['serie']), ep['temporada'], ep['episodio'])))
            feitos += 1 if rem else 0
            erros += er
        self.atualizar()
        self.var_msg.set(f'Jellyfin: {feitos} episodio(s) marcado(s) como assistido(s).  ' + self.var_msg.get())
        if erros and not auto:
            messagebox.showwarning('Alguns arquivos nao foram removidos', '\n'.join(erros))
        self.app.rescan_jellyfin()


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
    cand = cand or env_embutido().get('SERIES_PASTA')
    if cand and os.path.isdir(cand):
        return os.path.abspath(cand)
    if os.path.isdir(os.path.join(base, PASTA_FERRAMENTAS)):
        return base
    return PASTA_PADRAO_EXE


def main():
    if '--agente' in sys.argv:                         # modo sem janela (Agendador de Tarefas): ver controle_agente.py
        sys.exit(controle_agente.principal(sys.modules[__name__], sys.argv))
    if '--bot' in sys.argv:                            # so o bot do Telegram, sem janela (bot.ps1)
        sys.exit(controle_agente.principal_bot(sys.modules[__name__], sys.argv))
    pasta = pasta_das_series()
    try:
        migrar_organizador(pasta)
    except OSError:
        pass
    App(pasta).mainloop()


if __name__ == '__main__':
    main()
