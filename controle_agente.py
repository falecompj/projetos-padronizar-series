"""Agente do Controle de series: faz em segundo plano (sem janela) o que importa quando o programa esta FECHADO:
atualizar a copia do Jellyfin, o calendario e o streaming (TMDB), baixar legendas, mandar os avisos do Telegram, o resumo semanal,
o backup do banco e o painel/.ics.

Uso (o mesmo .exe/.py do programa):
    ControleSeries.exe --agente              uma rodada e sai (ideal para o Agendador de Tarefas, a cada 15 min)
    ControleSeries.exe --agente --loop 15    fica rodando e repete a cada 15 minutos
Instalacao no Windows: instalar_agente.ps1 (cria a tarefa agendada).
    ControleSeries.exe --bot                 so o bot do Telegram, sem janela, resposta imediata (controlado por bot.ps1)

Com a janela do programa ABERTA, o agente nao faz nada (a janela ja faz tudo): evita avisos e downloads em dobro.
Log: _Organizador\\agente.log
"""
import os
import sys
import threading
import time
import traceback
from datetime import datetime

import padronizar_avisos as av
import padronizar_db as pdb
import padronizar_extras as ext
try:
    import padronizar_bot                  # comandos do Telegram (o agente atende o bot quando a janela esta fechada)
except ImportError:
    padronizar_bot = None

PASSOS = ('pasta', 'jellyfin', 'assistidos', 'calendario', 'streaming', 'legendas', 'avisos')


def _sim(v, padrao=False):
    return av._sim(v, padrao)


# ---- janela aberta? (a janela grava um "sinal de vida" a cada minuto)
def arq_sinal(pasta_cfg):
    return os.path.join(pasta_cfg, 'gui_ativa.txt')


def marcar_janela_ativa(pasta_cfg):
    try:
        with open(arq_sinal(pasta_cfg), 'w') as f:
            f.write(str(time.time()))
    except OSError:
        pass


def janela_ativa(pasta_cfg, agora=None, tolerancia=180):
    try:
        with open(arq_sinal(pasta_cfg)) as f:
            return (agora or time.time()) - float(f.read().strip()) < tolerancia
    except (OSError, ValueError):
        return False


# ---- bot dedicado (--bot): outro processo atende o Telegram; janela e agente deixam de ler o bot
def arq_bot(pasta_cfg):
    return os.path.join(pasta_cfg, 'bot_ativo.txt')


def marcar_bot_ativo(pasta_cfg):
    try:
        with open(arq_bot(pasta_cfg), 'w') as f:
            f.write(f'{time.time()} {os.getpid()}')
    except OSError:
        pass


def bot_dedicado_ativo(pasta_cfg, agora=None, tolerancia=60, ignorar_pid=None):
    try:
        with open(arq_bot(pasta_cfg)) as f:
            t, _, pid = f.read().strip().partition(' ')
        if ignorar_pid and pid == str(ignorar_pid):
            return False
        return (agora or time.time()) - float(t) < tolerancia
    except (OSError, ValueError):
        return False


# ---- log (arquivo pequeno, sem crescer para sempre)
def escrever_log(pasta_cfg, texto, nome='agente.log'):
    arq = os.path.join(pasta_cfg, nome)
    try:
        if os.path.exists(arq) and os.path.getsize(arq) > 300_000:
            with open(arq, 'rb') as f:
                f.seek(-150_000, os.SEEK_END)
                resto = f.read()
            with open(arq, 'wb') as f:
                f.write(resto)
        with open(arq, 'a', encoding='utf-8') as f:
            f.write(f"{datetime.now():%Y-%m-%d %H:%M:%S}  {texto}\n")
    except OSError:
        pass


def _acompanhadas(L, pasta, db):
    """Nomes das series acompanhadas (status 'acompanhando'): as dos grupos e as que estao nas pastas."""
    eps = L.listar_biblioteca(pasta)
    info = pdb.ler_series_info(db)
    return [nome for k, (nome, _g) in sorted(L.todas_series(pasta, eps).items())
            if (info.get(k) or {}).get('status', 'acompanhando') == 'acompanhando']


_VISTOS_PASTA = {}                       # nome -> tamanho da leitura anterior (arquivo que ainda cresce nao e movido)
_TRAVA_PASTA = threading.Lock()
_RESCAN_PASTA = [0.0]
_ALIAS_TENTADO = {}                     # serie sem grupo -> quando tentou achar o nome em portugues no TMDB (de novo so apos 6 h)
_ESPERANDO = {}                         # arquivo -> motivo ja avisado no log (avisa so quando muda)


def ciclo_pasta(L, pasta, log=print):
    """O mesmo ciclo do monitor da janela: organiza os arquivos do programa, le a pasta, renomeia/move para
    Grupo\\Serie\\Serie SxxExx (video e legenda) e pede ao Jellyfin para atualizar. Devolve o texto do que fez ('' se nada).
    Desligue com agente_monitor_pasta = nao; para so listar, agente_monitor_aplicar = nao."""
    if not _TRAVA_PASTA.acquire(False):
        return ''                                           # outro ciclo ainda rodando
    try:
        if not config_sim_agente(L, pasta, 'agente_monitor_pasta', True) or not os.path.isdir(pasta):
            return ''
        L.garantir_config(pasta)
        L.organizar_pasta(pasta)
        itens, sem_grupo = L.escanear(pasta, _VISTOS_PASTA, forcar=False)
        partes = []
        if sem_grupo:                                     # arquivo em ingles de uma serie que o Grupos tem em portugues (ou vice-versa)
            feitas = _resolver_alias(L, pasta, sem_grupo)
            if feitas:
                itens, sem_grupo = L.escanear(pasta, _VISTOS_PASTA, forcar=False)
                for ing, pt, ok in feitas:
                    if not ok or ing.lower() in {x.lower() for x in sem_grupo}:     # nao resolveu: desfaz a excecao
                        _remover_excecao(L, pasta, ing)
                    else:
                        partes.append(f'Pasta: "{ing}" reconhecida como "{pt}" (grupo ja definido); excecao criada em Excecoes.')
        atuais = {i['original']: i['status'] for i in itens if i['status'] != 'OK'}
        for orig, motivo in atuais.items():              # diz no log POR QUE um arquivo nao foi movido (uma vez por motivo)
            if _ESPERANDO.get(orig) != motivo:
                partes.append(f'Pasta: aguardando "{orig}" - {motivo.lower()}')
        _ESPERANDO.clear()
        _ESPERANDO.update(atuais)
        if sem_grupo:
            try:
                novas = L.registrar_sem_grupo(pasta, sem_grupo)
            except OSError:
                novas = []
            if novas:
                partes.append('Serie(s) sem grupo, adicionada(s) comentada(s) em Grupos: ' + ', '.join(novas))
            _avisar_sem_grupo(L, pasta, sem_grupo, partes)
        if config_sim_agente(L, pasta, 'agente_monitor_aplicar', True) and any(i['status'] == 'OK' for i in itens):
            feitos, erros = L.aplicar(pasta, itens, forcar=False)
            if feitos:
                partes.append(f'Pasta: {feitos} arquivo(s) renomeado(s)/movido(s).')
                _rescan_jellyfin(L, pasta)
            for e in erros[:5]:
                partes.append('Pasta: falhou - ' + e)
        return ' | '.join(partes)
    finally:
        _TRAVA_PASTA.release()


def _resolver_alias(L, pasta, sem_grupo):
    """Para cada serie sem grupo, procura no TMDB o nome em portugues; se esse nome ja esta em Grupos com um grupo valido,
    cria a excecao 'nome do arquivo = nome do Grupos'. Assim video, legenda e pasta usam o mesmo nome e o video vai para o grupo.
    Devolve [(nome no arquivo, nome do Grupos, criou)]. Desligue com agente_alias_tmdb = nao."""
    if not config_sim_agente(L, pasta, 'agente_alias_tmdb', True):
        return []
    try:
        chave = ext.tmdb_chave(L.env_dicts(pasta))
    except Exception:
        chave = ''
    if not chave:
        return []
    db = L.banco(pasta)
    ativos = {ext.norm(k): k for k, v in L.ler_config(pasta, 'grupos').items() if L.nome_seguro(v)}
    feitas = []
    for serie in sorted(sem_grupo):
        t = _ALIAS_TENTADO.get(serie.lower())
        if t and time.time() - t < 6 * 3600:
            continue
        _ALIAS_TENTADO[serie.lower()] = time.time()
        try:
            pt = ext.tmdb_nome_pt(serie, chave)
        except Exception:
            _ALIAS_TENTADO[serie.lower()] = time.time() - 6 * 3600 + 600        # falha de rede: tenta de novo em 10 min
            continue
        if not pt or ext.norm(pt) == ext.norm(serie):
            continue
        k = ativos.get(ext.norm(pt))
        if not k:
            continue
        with pdb.conexao(db) as c:
            r = c.execute('SELECT serie FROM grupos WHERE chave = ?', (k,)).fetchone()
            nome = r['serie'] if r else pt
            if L.nome_seguro(nome) != nome:                  # nome com caractere proibido em arquivo do Windows (: ? * etc.): nao serve de nome de arquivo
                continue
            c.execute('INSERT OR REPLACE INTO excecoes (chave, serie, valor, ativo) VALUES (?, ?, ?, 1)', (serie.lower(), serie, nome))
        feitas.append((serie, nome, True))
    return feitas


def _remover_excecao(L, pasta, serie):
    with pdb.conexao(L.banco(pasta)) as c:
        c.execute('DELETE FROM excecoes WHERE chave = ?', (serie.lower(),))


def _avisar_sem_grupo(L, pasta, sem_grupo, partes):
    """Avisa pelo Telegram, uma vez por serie, que ela ficou sem grupo: o arquivo so e renomeado e continua na raiz.
    Desligue com agente_aviso_sem_grupo = nao."""
    if not config_sim_agente(L, pasta, 'agente_aviso_sem_grupo', True):
        return
    db = L.banco(pasta)
    novas = [s for s in sorted(sem_grupo) if not pdb.meta_ler(db, 'aviso_sem_grupo:' + s.lower())]
    if not novas:
        return
    cfg = av.telegram_cfg(L.env_dicts(pasta))
    if not cfg:
        return
    linhas = ['📺 Série sem grupo (o arquivo foi só renomeado e continua na pasta principal):']
    linhas += [f'• {s}' for s in novas]
    linhas.append('Defina o grupo (Eu ou Eu e Esposa) em Manutenção > Grupos: troque o ??? da linha dessa série. Em até 1 minuto o agente move o arquivo.')
    try:
        av.telegram_enviar(cfg, '\n'.join(linhas))
    except Exception as e:
        partes.append(f'Aviso de serie sem grupo nao enviado: {e}')
        return
    for s in novas:
        pdb.meta_gravar(db, 'aviso_sem_grupo:' + s.lower(), datetime.now().strftime('%Y-%m-%dT%H:%M:%S'))
    partes.append('Pasta: avisei pelo Telegram da(s) serie(s) sem grupo: ' + ', '.join(novas))


def config_sim_agente(L, pasta, chave, padrao):
    try:
        return L.config_sim(pasta, chave, 'sim' if padrao else 'nao')
    except Exception:
        return padrao


def _rescan_jellyfin(L, pasta):
    """Avisa o Jellyfin (no maximo 1 vez a cada 20 s), como a janela faz depois de renomear."""
    if time.time() - _RESCAN_PASTA[0] < 20 or not config_sim_agente(L, pasta, 'jellyfin_atualizar', True):
        return
    try:
        jf = ext.jellyfin_cfg(L.env_dicts(pasta))
        if jf:
            _RESCAN_PASTA[0] = time.time()
            ext.jellyfin_atualizar_biblioteca(jf)
    except Exception:
        pass


def uma_rodada(L, pasta, passos=None, log=print):
    """Roda os passos pedidos, cada um isolado (rede fora ou chave errada nao derruba os demais).
    L = modulo da logica (padronizar_nomes_gui). Devolve a lista de textos (tambem enviados a `log`)."""
    passos = set(passos or PASSOS)
    L.garantir_config(pasta)
    db = L.banco(pasta)
    envs = L.env_dicts(pasta)
    cfg = pdb.ler_dict(db, 'config')
    saida = []

    def dizer(t):
        saida.append(t)
        log(t)

    def passo(nome, f):
        try:
            r = f()
            if r:
                dizer(r)
        except Exception as e:
            dizer(f'{nome}: falhou - {e}')
            L.registrar_erro(pasta, f'agente {nome}', traceback.format_exc())

    def pasta_():
        return ciclo_pasta(L, pasta)

    def jellyfin():
        jf = ext.jellyfin_cfg(envs)
        if not jf or not jf.get('usuario'):
            return ''
        ult = pdb.jf_atualizado_em(db)
        try:
            if ult and (datetime.now() - datetime.strptime(ult, '%Y-%m-%dT%H:%M:%S')).total_seconds() < 600:
                return ''
        except ValueError:
            pass
        snap = ext.jellyfin_snapshot(jf)
        pdb.gravar_jf(db, snap['series'], snap['episodios'], snap['proximos'])
        ext.calendario_do_jellyfin(db, snap['proximos'])
        pdb.corrigir_datas_assistidas(db, ext.datas_reais_vistos(pdb.ler_jf_episodios(db)))
        return ''

    def assistidos():
        """Episodios que o Jellyfin marcou como vistos saem da pasta (Lixeira, da para recuperar) e ficam em 'assistidas'; a pasta da
        serie sai quando nao sobra nenhum video. Depois pede o rescan e tira do Jellyfin a serie cuja pasta nao existe mais.
        Desligar: config 'agente_remover_assistidos' = nao."""
        if not _sim(cfg.get('agente_remover_assistidos'), True):
            return ''
        jf = ext.jellyfin_cfg(envs)
        if not jf or not jf.get('usuario'):
            return ''
        ult = pdb.meta_ler(db, 'agente_limpeza_ultimo')
        if ult and time.time() - float(ult) < 10 * 60 - 30:
            return ''
        pdb.meta_gravar(db, 'agente_limpeza_ultimo', time.time())
        eps = [e for e in L.listar_biblioteca(pasta) if e['tem_video']]
        lista = ext.vistos_no_jellyfin(eps, ext.jellyfin_vistos(jf)) if eps else []
        try:
            datas = {(ext.chave_serie(v['serie']), v['temporada'], v['episodio']): v['ultima_reproducao']
                     for v in pdb.ler_jf_episodios(db).values() if v.get('visto') and v.get('ultima_reproducao')}
        except Exception:
            datas = {}
        feitos, erros = [], []
        for ep in lista:
            rem, er = L.remover_episodio(pasta, ep, True, datas.get((ext.chave_serie(ep['serie']), ep['temporada'], ep['episodio'])))
            if rem:
                feitos.append(f"{ep['serie']} S{ep['temporada']:02d}E{ep['episodio']:02d}")
            erros += er
        if feitos:
            try:
                ext.jellyfin_atualizar_biblioteca(jf)
            except ext.ErroExterno:
                pass
        orfas = []
        try:
            for item_id, nome, caminho in ext.jellyfin_series_orfas(jf, pasta):
                ext.jellyfin_remover_item(jf, item_id)
                orfas.append(nome)
        except ext.ErroExterno as e:
            erros.append(f'Jellyfin (series sem pasta): {e}')
        partes = []
        if feitos:
            partes.append(f"Assistidos removidos ({len(feitos)}, na Lixeira): " + ', '.join(feitos[:8]) + ('...' if len(feitos) > 8 else ''))
        if orfas:
            partes.append('Series sem pasta tiradas do Jellyfin: ' + ', '.join(orfas))
        if erros:
            partes.append('Avisos: ' + '; '.join(erros[:3]))
        return ' | '.join(partes)

    def calendario():
        chave = ext.tmdb_chave(envs)
        horas = max(1, av._num(cfg.get('calendario_horas'), 12))
        if not chave or not ext.calendario_velho(pdb.ler_calendario(db), horas):
            return ''
        ok, erros, novos = ext.atualizar_calendario(db, _acompanhadas(L, pasta, db), chave, pdb.ler_estado(db))
        if novos:
            pdb.gravar_estado(db, novos)
        return f'Calendario atualizado: {ok} serie(s).' + (f' Sem dados: {len(erros)}.' if erros else '')

    def streaming():
        chave = ext.tmdb_chave(envs)
        if not chave or not _sim(cfg.get('streaming'), True):
            return ''
        ok, erros = ext.atualizar_streaming(db, _acompanhadas(L, pasta, db), chave, pdb.ler_estado(db), pdb.ler_calendario(db),
                                            ext.tmdb_pais(envs))
        return f'Streaming atualizado: {ok} serie(s).' if ok else ''

    def legendas():
        if not _sim(cfg.get('legenda_automatica')):
            return ''
        minutos = max(5, av._num(cfg.get('legenda_auto_minutos'), 30))
        ult = pdb.meta_ler(db, 'agente_legendas_ultimo')
        if ult and time.time() - float(ult) < minutos * 60 - 30:
            return ''
        cred = L.legendas_serie.credenciais(envs) if L.legendas_serie else ('', '')
        subdl = ext.subdl_cfg(envs)
        if not (cred[0] and cred[1]) and not subdl:
            return 'Legendas automaticas: defina LEGENDAS_EMAIL/LEGENDAS_SENHA ou SUBDL_API_KEY no .env.'
        pdb.meta_gravar(db, 'agente_legendas_ultimo', time.time())
        eps = L.listar_biblioteca(pasta)
        cands = ext.candidatos_legenda(eps, L.ler_ignoradas(pasta), pdb.ler_legenda_auto(db), av._num(cfg.get('legenda_auto_retry_horas'), 6))
        if not cands:
            return ''
        cli = L.legendas_serie.Cliente(*cred) if (L.legendas_serie and cred[0] and cred[1]) else None
        estado = pdb.ler_estado(db)
        baixadas, novos = ext.baixar_legendas_auto(db, cli, cands, estado, subdl=subdl, resumo={})
        if novos:
            pdb.gravar_estado(db, novos)
        if baixadas:
            jf = ext.jellyfin_cfg(envs)
            if jf and _sim(cfg.get('jellyfin_atualizar'), True):
                try:
                    ext.jellyfin_atualizar_biblioteca(jf)
                except ext.ErroExterno:
                    pass
            try:
                av.avisar_legendas(db, envs, baixadas)
            except ext.ErroExterno as e:
                dizer(f'Aviso de legenda nao enviado: {e}')
            return f'Legendas automaticas: {len(baixadas)} baixada(s).'
        return ''

    def avisos():
        for t in av.rotinas(L, pasta, envs):
            dizer(t)
        return ''

    for nome, f in (('pasta', pasta_), ('jellyfin', jellyfin), ('assistidos', assistidos), ('calendario', calendario), ('streaming', streaming), ('legendas', legendas),
                    ('avisos', avisos)):
        if nome in passos:
            passo(nome, f)
    return saida


def principal(L, argv):
    """Ponto de entrada de `--agente`. Devolve o codigo de saida."""
    pasta = L.pasta_das_series()
    try:
        L.migrar_organizador(pasta)
    except OSError:
        pass
    pasta_cfg = L.dir_cfg(pasta)
    os.makedirs(pasta_cfg, exist_ok=True)
    loop = None
    if '--loop' in argv:
        i = argv.index('--loop')
        try:
            loop = max(1, int(argv[i + 1]))
        except (IndexError, ValueError):
            loop = 15
    trava = os.path.join(pasta_cfg, 'agente.trava')

    def rodada():
        if janela_ativa(pasta_cfg):
            return                                          # a janela aberta ja cuida de tudo
        try:                                                # outra rodada ainda em andamento (tarefa agendada nao empilha)
            if time.time() - os.path.getmtime(trava) < 20 * 60:
                return
        except OSError:
            pass
        with open(trava, 'w') as f:
            f.write(str(os.getpid()))
        try:
            uma_rodada(L, pasta, log=lambda t: escrever_log(pasta_cfg, t))
        except Exception:
            escrever_log(pasta_cfg, 'erro inesperado: ' + traceback.format_exc().splitlines()[-1])
            L.registrar_erro(pasta, 'agente', traceback.format_exc())
        finally:
            try:
                os.remove(trava)
            except OSError:
                pass
    def atender_bot(espera=0):
        """Responde os comandos do bot (so quando a janela esta fechada e nao ha bot dedicado: so um programa le o bot por vez)."""
        if not padronizar_bot or janela_ativa(pasta_cfg) or bot_dedicado_ativo(pasta_cfg):
            return 0
        try:
            n, _ = padronizar_bot.atender(L, pasta, L.env_dicts(pasta), log=lambda t: escrever_log(pasta_cfg, t), espera=espera)
            return n
        except Exception:
            escrever_log(pasta_cfg, 'bot: erro inesperado: ' + traceback.format_exc().splitlines()[-1])
            return 0
    atender_bot()
    if loop:
        if padronizar_bot:
            # o agente tambem atende o bot: mesmo cache do --bot (a lista das pastas e renovada em segundo plano; o comando nunca espera a leitura)
            padronizar_bot.BIB_TTL = 600

            def refresco():
                while True:
                    if not janela_ativa(pasta_cfg) and not bot_dedicado_ativo(pasta_cfg):
                        try:
                            padronizar_bot.biblioteca(L, pasta, forcar=True)
                        except Exception:
                            pass
                    time.sleep(60)
            threading.Thread(target=refresco, daemon=True).start()

        def monitor_pasta():                                # monitora a pasta como a janela (a cada N s), sem esperar a rodada longa
            while True:
                seg = 60
                try:
                    seg = max(10, L.config_num(pasta, 'agente_monitor_segundos', 60))
                    if not janela_ativa(pasta_cfg):
                        t = ciclo_pasta(L, pasta)
                        if t:
                            escrever_log(pasta_cfg, t)
                except Exception:
                    escrever_log(pasta_cfg, 'pasta: erro inesperado: ' + traceback.format_exc().splitlines()[-1])
                time.sleep(seg)
        threading.Thread(target=monitor_pasta, daemon=True).start()

        def laco_bot():                                     # numa linha propria: o bot responde mesmo durante uma rodada longa
            while True:
                t0 = time.time()
                n = atender_bot(espera=20)
                if not n and time.time() - t0 < 2:
                    time.sleep(2)
        threading.Thread(target=laco_bot, daemon=True).start()
    rodada()
    while loop:
        time.sleep(loop * 60)
        rodada()
    return 0


def principal_bot(L, argv):
    """`--bot`: processo so do bot do Telegram (sem janela). Espera longa no Telegram: o comando e atendido na hora."""
    pasta = L.pasta_das_series()
    try:
        L.migrar_organizador(pasta)
    except OSError:
        pass
    pasta_cfg = L.dir_cfg(pasta)
    os.makedirs(pasta_cfg, exist_ok=True)

    def log(t):
        escrever_log(pasta_cfg, t, 'bot.log')
    if not padronizar_bot:
        log('padronizar_bot.py nao encontrado.')
        return 1
    if bot_dedicado_ativo(pasta_cfg, ignorar_pid=os.getpid()):
        log('Ja existe um bot dedicado rodando; este foi encerrado.')
        return 0
    padronizar_bot.BIB_TTL = 600                            # o refresco abaixo mantem o cache novo; o comando nunca espera a leitura das pastas

    def refresco():
        while True:
            try:
                padronizar_bot.biblioteca(L, pasta, forcar=True)
            except Exception:
                pass
            time.sleep(60)
    threading.Thread(target=refresco, daemon=True).start()
    log(f'Bot dedicado iniciado (PID {os.getpid()}, versao {padronizar_bot.VERSAO}).')
    falhas = 0
    while True:
        marcar_bot_ativo(pasta_cfg)
        t0, n = time.time(), 0
        try:
            n, _ = padronizar_bot.atender(L, pasta, L.env_dicts(pasta), log=log, espera=20)
        except Exception:
            log('erro inesperado: ' + traceback.format_exc().splitlines()[-1])
            try:
                L.registrar_erro(pasta, 'bot', traceback.format_exc())
            except Exception:
                pass
        if n == 0 and time.time() - t0 < 2:                 # sem rede / bot desligado no .env: nao fica em laco apertado
            falhas = min(falhas + 1, 5)
            time.sleep(min(10, 1 + falhas * 2))
        else:
            falhas = 0
