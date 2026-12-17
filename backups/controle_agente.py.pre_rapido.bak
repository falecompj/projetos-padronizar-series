"""Agente do Controle de series: faz em segundo plano (sem janela) o que importa quando o programa esta FECHADO:
atualizar a copia do Jellyfin, o calendario e o streaming (TMDB), baixar legendas, mandar os avisos do Telegram, o resumo semanal,
o backup do banco e o painel/.ics.

Uso (o mesmo .exe/.py do programa):
    ControleSeries.exe --agente              uma rodada e sai (ideal para o Agendador de Tarefas, a cada 15 min)
    ControleSeries.exe --agente --loop 15    fica rodando e repete a cada 15 minutos
Instalacao no Windows: instalar_agente.ps1 (cria a tarefa agendada).

Com a janela do programa ABERTA, o agente nao faz nada (a janela ja faz tudo): evita avisos e downloads em dobro.
Log: _Organizador\\agente.log
"""
import os
import sys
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

PASSOS = ('jellyfin', 'calendario', 'streaming', 'legendas', 'avisos')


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


# ---- log (arquivo pequeno, sem crescer para sempre)
def escrever_log(pasta_cfg, texto):
    arq = os.path.join(pasta_cfg, 'agente.log')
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

    for nome, f in (('jellyfin', jellyfin), ('calendario', calendario), ('streaming', streaming), ('legendas', legendas),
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
    def atender_bot():
        """Responde os comandos do bot (so quando a janela esta fechada: so um programa pode ler o bot por vez)."""
        if not padronizar_bot or janela_ativa(pasta_cfg):
            return
        try:
            padronizar_bot.atender(L, pasta, L.env_dicts(pasta), log=lambda t: escrever_log(pasta_cfg, t))
        except Exception:
            escrever_log(pasta_cfg, 'bot: erro inesperado: ' + traceback.format_exc().splitlines()[-1])
    atender_bot()
    rodada()
    while loop:
        fim = time.time() + loop * 60
        while time.time() < fim:                            # entre uma rodada e outra, atende o bot a cada ~6 s
            atender_bot()
            time.sleep(max(0, min(6, fim - time.time())))
        rodada()
    return 0
