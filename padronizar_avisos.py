"""Avisos e rotinas em segundo plano do Controle de series (SEM tkinter, so biblioteca padrao).

  - Telegram: aviso de episodio que saiu / esta pronto para assistir / estreia hoje ou amanha / legenda baixada
  - Resumo semanal (Telegram e/ou e-mail)
  - Backup automatico do banco (pasta do Meu Drive, por exemplo)
  - Calendario de estreias (.ics, para o Google Agenda) e painel HTML para o celular

Tudo que e segredo ou caminho fica no .env (nada fixo no codigo):
  TELEGRAM_BOT_TOKEN   token do bot (fale com @BotFather no Telegram: /newbot)
  TELEGRAM_CHAT_ID     seu id de conversa (pode ser mais de um, separados por virgula); o botao "Descobrir" da aba Avisos acha
  EMAIL_SMTP_HOST, EMAIL_SMTP_PORT (587), EMAIL_USUARIO, EMAIL_SENHA, EMAIL_REMETENTE, EMAIL_DESTINO (varios: virgula),
  EMAIL_SEGURANCA (starttls = padrao | ssl | nenhuma)
  BACKUP_PASTA         pasta de destino do backup do banco (ex.: pasta do Meu Drive)
  PAINEL_HTML          arquivo do painel para o celular (padrao: BACKUP_PASTA\\painel.html)
  CALENDARIO_ICS       arquivo do calendario de estreias (padrao: BACKUP_PASTA\\estreias.ics)
As opcoes (ligar/desligar, dia do resumo...) ficam no banco, na aba Manutencao > Avisos.
"""
import html
import json
import os
import http.client
import re
import smtplib
import socket
import ssl
import time
import urllib.error
import urllib.request
from datetime import date, datetime, timedelta
from email.message import EmailMessage

import padronizar_cores as cores
import padronizar_db as pdb
import padronizar_extras as ext

ErroExterno = ext.ErroExterno
SIM = ('sim', 's', '1', 'true', 'verdadeiro', 'yes', 'y')


def _sim(valor, padrao=False):
    if valor is None or str(valor).strip() == '':
        return padrao
    return str(valor).strip().lower() in SIM


def _dbr(txt):
    """'20/12/2026' -> date (None se nao for data)."""
    try:
        return datetime.strptime((txt or '')[:10], '%d/%m/%Y').date()
    except ValueError:
        return None


def _num(valor, padrao):
    try:
        return int(str(valor).strip())
    except (TypeError, ValueError):
        return padrao


# ------------------------------------------------------------------ Telegram
def telegram_cfg(envs):
    """{'token', 'chats': [ids]} ou None se faltar o token ou o id no .env."""
    token = ext.pega_env(envs, 'TELEGRAM_BOT_TOKEN')
    chats = [c.strip() for c in re.split(r'[;,\s]+', ext.pega_env(envs, 'TELEGRAM_CHAT_ID')) if c.strip()]
    return {'token': token, 'chats': chats} if token and chats else None


class _Conexao4(http.client.HTTPSConnection):
    """HTTPS que tenta IPv4 primeiro e limita a conexao + negociacao TLS a 8 s (depois vale o tempo normal da chamada).
    Evita o erro 'The handshake operation timed out' esperar 30 s: falha rapido e a proxima rota/tentativa assume."""

    def connect(self):
        if getattr(self, '_tunnel_host', None):                       # via proxy: comportamento normal
            return super().connect()
        espera = self.timeout if isinstance(self.timeout, (int, float)) else 30
        try:
            destino = socket.getaddrinfo(self.host, self.port, socket.AF_INET, socket.SOCK_STREAM)[0][4]
        except OSError:
            return super().connect()
        sock = socket.create_connection(destino, 8)
        try:
            self.sock = self._context.wrap_socket(sock, server_hostname=self.host)
        except BaseException:
            sock.close()
            raise
        self.sock.settimeout(espera)


class _Https4(urllib.request.HTTPSHandler):
    def https_open(self, req):
        return self.do_open(_Conexao4, req, context=self._context)


_TG_PROXY = ['']          # TELEGRAM_PROXY do .env (so se a rede exigir proxy)
_TG_PREF = [0]            # rota que funcionou da ultima vez


def definir_proxy(proxy):
    _TG_PROXY[0] = (proxy or '').strip()


def _rotas():
    """Ordem: proxy do .env (se houver), padrao do Windows (inclui o proxy do sistema), conexao direta sem proxy."""
    r = []
    if _TG_PROXY[0]:
        r.append(urllib.request.build_opener(urllib.request.ProxyHandler({'http': _TG_PROXY[0], 'https': _TG_PROXY[0]}), _Https4()))
    r.append(urllib.request.build_opener(_Https4()))
    r.append(urllib.request.build_opener(urllib.request.ProxyHandler({}), _Https4()))
    return r


def _tg(token, metodo, **corpo):
    """Chama a API do bot, tentando outras rotas se a conexao falhar (2 rodadas). O erro NUNCA mostra o token."""
    url = f'https://api.telegram.org/bot{token}/{metodo}'
    dados = json.dumps(corpo).encode('utf-8')
    rotas = _rotas()
    ordem = [min(_TG_PREF[0], len(rotas) - 1)] + [i for i in range(len(rotas)) if i != min(_TG_PREF[0], len(rotas) - 1)]
    erro, r = '', None
    for rodada in range(2):
        for i in ordem:
            req = urllib.request.Request(url, data=dados, method='POST',
                                         headers={'Content-Type': 'application/json', 'Accept': 'application/json', 'User-Agent': ext.USER_AGENT})
            try:
                with rotas[i].open(req, timeout=30) as resp:
                    bruto = resp.read()
                _TG_PREF[0] = i
                r = json.loads(bruto) if bruto else None
                break
            except urllib.error.HTTPError as e:                       # o Telegram respondeu: trocar de rota nao adianta
                raise ErroExterno(f'HTTP {e.code} em {metodo}')
            except ValueError:
                raise ErroExterno('resposta que nao e JSON (endereco errado?)')
            except Exception as e:                                    # sem conexao / handshake lento: proxima rota
                erro = str(getattr(e, 'reason', e)).replace(token, '***')
        else:
            time.sleep(1)
            continue
        break
    else:
        raise ErroExterno('sem conexao: ' + erro)
    if not (r or {}).get('ok'):
        raise ErroExterno('Telegram recusou: ' + str((r or {}).get('description', 'resposta inesperada')).replace(token, '***'))
    return r.get('result')


def _partes(texto, limite=3800):
    """Quebra o texto em pedacos que cabem numa mensagem do Telegram (4096), sempre em fim de linha."""
    partes, atual = [], ''
    for linha in texto.split('\n'):
        while len(linha) > limite:
            partes.append(linha[:limite])
            linha = linha[limite:]
        if len(atual) + len(linha) + 1 > limite:
            partes.append(atual)
            atual = ''
        atual += linha + '\n'
    if atual.strip():
        partes.append(atual)
    return [p.rstrip('\n') for p in partes if p.strip()]


def telegram_enviar(cfg, texto):
    for chat in cfg['chats']:
        for parte in _partes(texto):
            _tg(cfg['token'], 'sendMessage', chat_id=chat, text=parte, disable_web_page_preview=True)


def telegram_testar(cfg):
    eu = _tg(cfg['token'], 'getMe')
    telegram_enviar(cfg, 'Controle de series: teste de aviso OK.')
    return f"Telegram: bot @{eu.get('username', '?')} enviou o teste para {len(cfg['chats'])} conversa(s)."


def telegram_descobrir_chats(token):
    """Ids de conversa de quem ja mandou mensagem ao bot (mande /start para o bot antes). [(id, nome)]"""
    achados = {}
    for u in _tg(token, 'getUpdates', limit=100, timeout=0) or []:
        m = u.get('message') or u.get('channel_post') or {}
        ch = m.get('chat') or {}
        if ch.get('id') is not None:
            achados[str(ch['id'])] = ' '.join(x for x in (ch.get('first_name'), ch.get('last_name'), ch.get('title')) if x) or str(ch['id'])
    return list(achados.items())


# ------------------------------------------------------------------ e-mail
def email_cfg(envs):
    host = ext.pega_env(envs, 'EMAIL_SMTP_HOST')
    destino = [d.strip() for d in re.split(r'[;,]+', ext.pega_env(envs, 'EMAIL_DESTINO')) if d.strip()]
    if not host or not destino:
        return None
    usuario = ext.pega_env(envs, 'EMAIL_USUARIO')
    seg = (ext.pega_env(envs, 'EMAIL_SEGURANCA') or 'starttls').lower()
    return {'host': host, 'porta': _num(ext.pega_env(envs, 'EMAIL_SMTP_PORT'), 465 if seg == 'ssl' else 587), 'usuario': usuario,
            'senha': ext.pega_env(envs, 'EMAIL_SENHA'), 'de': ext.pega_env(envs, 'EMAIL_REMETENTE') or usuario, 'para': destino,
            'seguranca': seg}


def email_enviar(cfg, assunto, texto, html_corpo=None):
    msg = EmailMessage()
    msg['Subject'], msg['From'], msg['To'] = assunto, cfg['de'], ', '.join(cfg['para'])
    msg.set_content(texto)
    if html_corpo:
        msg.add_alternative(html_corpo, subtype='html')
    try:
        if cfg['seguranca'] == 'ssl':
            srv = smtplib.SMTP_SSL(cfg['host'], cfg['porta'], timeout=30, context=ssl.create_default_context())
        else:
            srv = smtplib.SMTP(cfg['host'], cfg['porta'], timeout=30)
        with srv:
            if cfg['seguranca'] == 'starttls':
                srv.starttls(context=ssl.create_default_context())
            if cfg['usuario']:
                srv.login(cfg['usuario'], cfg['senha'])
            srv.send_message(msg)
    except (smtplib.SMTPException, OSError) as e:
        raise ErroExterno(f'e-mail: {e}')


def email_testar(cfg):
    email_enviar(cfg, 'Controle de series: teste', 'Teste de e-mail do Controle de series: OK.')
    return f"E-mail de teste enviado para {', '.join(cfg['para'])}."


# ------------------------------------------------------------------ texto dos avisos
def _faixas(pares):
    """[(t, e)] -> 'S15E03-E07, S16E01' (agrupa episodios seguidos da mesma temporada)."""
    pares = sorted(set(pares))
    saida, i = [], 0
    while i < len(pares):
        t, e = pares[i]
        j = i
        while j + 1 < len(pares) and pares[j + 1] == (t, pares[j][1] + 1):
            j += 1
        saida.append(ext.se_txt(t, e) if j == i else f'{ext.se_txt(t, e)}-E{pares[j][1]:02d}')
        i = j + 1
    return ', '.join(saida)


def _agrupar(linhas):
    por = {}
    for r in linhas:
        por.setdefault(r['serie'], []).append((r['t'], r['e']))
    return por


def _quando(r, hoje):
    d = _dbr(r.get('data'))
    if not d:
        return r.get('data') or ''
    dias = (d - hoje).days
    return 'hoje' if dias == 0 else 'amanha' if dias == 1 else d.strftime('%d/%m')


def montar_avisos(linhas, enviados, tipos, hoje=None, streams=None):
    """Aviso novo = linha da lista de links cuja chave ainda nao foi enviada. tipos = {'pronto','saiu','estreia'} ligados.
    Devolve {'texto': str, 'chaves': [..], 'n': int} (texto vazio se nada novo)."""
    hoje = hoje or date.today()
    streams = {x.lower() for x in (streams or ())}      # series de streaming: sem link de legenda e sem 'nao esta na pasta'
    pronto, saiu, saiu_stream, estreia, chaves = [], [], [], [], []
    for r in linhas:
        k = r['serie'].lower()
        if r['tipo'] == ext.TIPO_ASSISTIR and 'pronto' in tipos:
            chave = f"pronto|{k}|{r['t']}|{r['e']}"
            if chave not in enviados:
                pronto.append(r)
                chaves.append(chave)
        elif r['tipo'] == ext.TIPO_ATRASADO and 'saiu' in tipos:
            chave = f"saiu|{k}|{r['t']}|{r['e']}"
            if chave not in enviados:
                (saiu_stream if k in streams else saiu).append(r)
                chaves.append(chave)
        elif r['tipo'] == ext.TIPO_FUTURO and 'estreia' in tipos:
            d = _dbr(r.get('data'))
            if d and 0 <= (d - hoje).days <= 1:
                chave = f"estreia|{k}|{r['t']}|{r['e']}|{d.isoformat()}"
                if chave not in enviados:
                    estreia.append(r)
                    chaves.append(chave)
    partes = []
    if estreia:
        partes.append('ESTREIA\n' + '\n'.join(f"- {r['serie']} {ext.se_txt(r['t'], r['e'])} ({_quando(r, hoje)})" for r in estreia))
    if saiu_stream:
        partes.append('SAIU NO STREAMING\n' + '\n'.join(f"- {r['serie']} {ext.se_txt(r['t'], r['e'])}" for r in saiu_stream))
    if saiu:
        partes.append('SAIU (ainda nao esta na pasta)\n' + '\n'.join(
            f"- {r['serie']} {ext.se_txt(r['t'], r['e'])}" + (f"\n  {r['url']}" if r['url'] else '') for r in saiu))
    if pronto:
        partes.append('PRONTO PARA ASSISTIR\n' + '\n'.join(f'- {s}: {_faixas(v)}' for s, v in sorted(_agrupar(pronto).items())))
    return {'texto': '\n\n'.join(partes), 'chaves': chaves, 'n': len(chaves)}


def tipos_ligados(cfg):
    return {t for t in ('pronto', 'saiu', 'estreia') if _sim(cfg.get(f'aviso_{t}'), True)}


def rodar_avisos(banco, envs, linhas, hoje=None, enviar=None):
    """Envia (uma vez) o que for novo. Na primeira vez so grava o que ja existe (sem inundar o Telegram) e avisa que ligou.
    Devolve texto de situacao ('' se nao fez nada)."""
    cfg = pdb.ler_dict(banco, 'config')
    if not _sim(cfg.get('telegram_avisos')):
        return ''
    tg = telegram_cfg(envs)
    if not tg:
        return 'Avisos: defina TELEGRAM_BOT_TOKEN e TELEGRAM_CHAT_ID no .env.'
    enviar = enviar or (lambda t: telegram_enviar(tg, t))
    enviados = pdb.avisos_enviados(banco)
    tipos = tipos_ligados(cfg)
    streams = {x.strip().lower() for x in (cfg.get('series_streaming') or '').split('|') if x.strip()}
    if not pdb.meta_ler(banco, 'avisos_baseline'):
        base = montar_avisos(linhas, enviados, tipos & {'pronto', 'saiu'}, hoje, streams)
        pdb.marcar_avisos(banco, base['chaves'])
        pdb.meta_gravar(banco, 'avisos_baseline', pdb.agora())
        enviar(f"Controle de series: avisos ligados. Agora: {sum(1 for r in linhas if r['tipo'] == ext.TIPO_ASSISTIR)} para assistir, "
               f"{sum(1 for r in linhas if r['tipo'] == ext.TIPO_ATRASADO)} atrasado(s). De agora em diante so aviso o que for novo.")
        return f"Avisos: ligados; {base['n']} item(ns) que ja existiam foram marcados como conhecidos."
    novo = montar_avisos(linhas, enviados, tipos, hoje, streams)
    if not novo['n']:
        return ''
    pdb.marcar_avisos(banco, novo['chaves'])            # marca antes: se o envio falhar, desfaz abaixo (nao repete nem perde)
    try:
        enviar(novo['texto'])
    except ErroExterno:
        with pdb.conexao(banco) as c:
            c.executemany('DELETE FROM avisos WHERE chave = ?', [(k,) for k in novo['chaves']])
        raise
    return f"Avisos: {novo['n']} item(ns) enviado(s) pelo Telegram."


def avisar_legendas(banco, envs, baixadas, enviar=None):
    """Aviso 'legenda baixada' (uma vez por arquivo). baixadas = caminhos dos .srt gravados."""
    cfg = pdb.ler_dict(banco, 'config')
    tg = telegram_cfg(envs)
    if not (_sim(cfg.get('telegram_avisos')) and _sim(cfg.get('aviso_legenda'), True) and tg and baixadas):
        return ''
    enviados = pdb.avisos_enviados(banco)
    novos = [(f'legenda|{os.path.basename(b).lower()}', os.path.splitext(os.path.basename(b))[0]) for b in baixadas]
    novos = [(k, n) for k, n in novos if k not in enviados]
    if not novos:
        return ''
    pdb.marcar_avisos(banco, [k for k, _n in novos])
    texto = 'LEGENDA BAIXADA\n' + '\n'.join(f'- {n}' for _k, n in novos)
    try:
        (enviar or (lambda t: telegram_enviar(tg, t)))(texto)
    except ErroExterno:
        with pdb.conexao(banco) as c:
            c.executemany('DELETE FROM avisos WHERE chave = ?', [(k,) for k, _n in novos])
        raise
    return f'Avisos: {len(novos)} legenda(s) avisada(s) pelo Telegram.'


# ------------------------------------------------------------------ resumo semanal
def montar_resumo(linhas, assistidos, hoje=None, dias=7):
    """Texto simples do resumo: assistidos na semana, para assistir, atrasados e estreias dos proximos `dias` dias."""
    hoje = hoje or date.today()
    n_sem = sum(1 for _s, _t, _e, dt in assistidos if (d := ext._data(dt)) and 0 <= (hoje - d).days < dias)
    ass = [r for r in linhas if r['tipo'] == ext.TIPO_ASSISTIR]
    atr = [r for r in linhas if r['tipo'] == ext.TIPO_ATRASADO]
    fut = []
    for r in linhas:
        if r['tipo'] == ext.TIPO_FUTURO and r.get('data'):
            d = _dbr(r.get('data'))
            if d and 0 <= (d - hoje).days <= dias:
                fut.append((d, r))
    out = [f'Resumo da semana - {hoje:%d/%m/%Y}', '', f'Assistidos nos ultimos {dias} dias: {n_sem}']
    out += ['', f'PARA ASSISTIR ({len(ass)})'] + ([f'- {s}: {_faixas(v)}' for s, v in sorted(_agrupar(ass).items())] or ['- nada na fila'])
    out += ['', f'ATRASADOS ({len(atr)})'] + ([f'- {s}: {_faixas(v)}' for s, v in sorted(_agrupar(atr).items())] or ['- nenhum'])
    out += ['', f'ESTREIAS NOS PROXIMOS {dias} DIAS ({len(fut)})']
    out += [f"- {d:%d/%m} {r['serie']} {ext.se_txt(r['t'], r['e'])}" for d, r in sorted(fut, key=lambda x: (x[0], x[1]['serie']))] or ['- nenhuma']
    return '\n'.join(out)


def resumo_devido(banco, agora=None):
    """True se ja passou o dia/hora do resumo desta semana e ele ainda nao foi enviado. Ao ligar pela 1a vez nao envia nada na hora."""
    cfg = pdb.ler_dict(banco, 'config')
    if not _sim(cfg.get('resumo_semanal')):
        return False
    agora = agora or datetime.now()
    dia, hora = min(6, max(0, _num(cfg.get('resumo_dia'), 6))), min(23, max(0, _num(cfg.get('resumo_hora'), 9)))
    marco = (agora - timedelta(days=agora.weekday())).replace(hour=hora, minute=0, second=0, microsecond=0) + timedelta(days=dia)
    ultimo = pdb.meta_ler(banco, 'resumo_ultimo')
    if not ultimo:
        pdb.meta_gravar(banco, 'resumo_ultimo', agora.strftime('%Y-%m-%dT%H:%M:%S'))
        return False
    try:
        feito = datetime.strptime(ultimo, '%Y-%m-%dT%H:%M:%S')
    except ValueError:
        feito = datetime.min
    return agora >= marco and feito < marco


def enviar_resumo(banco, envs, linhas, agora=None):
    """Envia o resumo por Telegram e/ou e-mail (o que estiver configurado). Devolve texto de situacao."""
    agora = agora or datetime.now()
    texto = montar_resumo(linhas, pdb.episodios_assistidos(banco), agora.date())
    canais, erros = [], []
    tg, em = telegram_cfg(envs), email_cfg(envs)
    if tg:
        try:
            telegram_enviar(tg, texto)
            canais.append('Telegram')
        except ErroExterno as e:
            erros.append(f'Telegram: {e}')
    if em:
        try:
            email_enviar(em, f'Controle de series - resumo de {agora:%d/%m/%Y}', texto, _html_texto(texto))
            canais.append('e-mail')
        except ErroExterno as e:
            erros.append(str(e))
    if not tg and not em:
        return 'Resumo: configure o Telegram ou o e-mail no .env.'
    if canais:
        pdb.meta_gravar(banco, 'resumo_ultimo', agora.strftime('%Y-%m-%dT%H:%M:%S'))
    return ('Resumo semanal enviado por ' + ' e '.join(canais) + '.' if canais else '') + (' Falhou: ' + '; '.join(erros) if erros else '')


def _html_texto(texto):
    corpo = '<br>'.join(html.escape(l) if not l.isupper() and not re.match(r'^[A-Z ]+\(', l) else f'<b>{html.escape(l)}</b>'
                        for l in texto.split('\n'))
    return f'<html><body style="font-family:Segoe UI,Arial,sans-serif;font-size:14px">{corpo}</body></html>'


# ------------------------------------------------------------------ backup automatico do banco
PADRAO_BACKUP = re.compile(r'^padronizar_\d{8}_\d{6}\.db$')


def backup_automatico(banco, destino, manter=14, forcar=False, agora=None):
    """Copia consistente do banco para `destino`, no maximo uma vez por dia (forcar=True ignora). Guarda as `manter` mais novas.
    Devolve o caminho da copia, ou None se hoje ja foi feita."""
    agora = agora or datetime.now()
    hoje = agora.strftime('%Y-%m-%d')
    if not forcar and pdb.meta_ler(banco, 'backup_auto_ultimo') == hoje:
        return None
    os.makedirs(destino, exist_ok=True)
    arq = os.path.join(destino, f'padronizar_{agora:%Y%m%d_%H%M%S}.db')
    pdb.copiar_banco(banco, arq)
    pdb.meta_gravar(banco, 'backup_auto_ultimo', hoje)
    antigos = sorted(n for n in os.listdir(destino) if PADRAO_BACKUP.match(n))
    for n in antigos[:max(0, len(antigos) - max(1, manter))]:
        try:
            os.remove(os.path.join(destino, n))
        except OSError:
            pass
    return arq


# ------------------------------------------------------------------ calendario .ics e painel HTML
def _ics_txt(t):
    return str(t).replace('\\', '\\\\').replace(';', '\\;').replace(',', '\\,').replace('\n', '\\n')


def gerar_ics(linhas, agora=None):
    """Calendario (.ics) com as estreias (dia inteiro). Importe no Google Agenda ou assine o arquivo."""
    agora = agora or datetime.utcnow()
    out = ['BEGIN:VCALENDAR', 'VERSION:2.0', 'PRODID:-//Controle de series//PT-BR//', 'CALSCALE:GREGORIAN',
           'X-WR-CALNAME:Estreias das minhas series']
    for r in linhas:
        if r['tipo'] != ext.TIPO_FUTURO or not r.get('data'):
            continue
        d = _dbr(r.get('data'))
        if not d:
            continue
        nome = f"{r['serie']} {ext.se_txt(r['t'], r['e'])}"
        out += ['BEGIN:VEVENT', f"UID:{re.sub(r'[^a-z0-9]+', '-', nome.lower())}-{d:%Y%m%d}@controle-series",
                f'DTSTAMP:{agora:%Y%m%dT%H%M%SZ}', f'DTSTART;VALUE=DATE:{d:%Y%m%d}', f'DTEND;VALUE=DATE:{d + timedelta(days=1):%Y%m%d}',
                f'SUMMARY:{_ics_txt(nome)}', 'TRANSP:TRANSPARENT']
        if r.get('url'):
            out.append(f"DESCRIPTION:{_ics_txt(r['url'])}")
        out.append('END:VEVENT')
    out.append('END:VCALENDAR')
    return '\r\n'.join(out) + '\r\n'


def gerar_painel_html(linhas, streaming=None, agora=None):
    """Pagina unica (sem internet, sem script) para abrir no celular: atrasados, para assistir e estreias. Cores para daltonismo
    (azul/laranja/cinza) e sempre com o nome da situacao escrito."""
    agora = agora or datetime.now()
    streaming = streaming or {}

    def secao(titulo, tipo, cor, vazio):
        itens = [r for r in linhas if r['tipo'] == tipo]
        if tipo == ext.TIPO_FUTURO:
            itens.sort(key=lambda r: (_dbr(r.get('data')) or date.max, r['serie']))
        h = [f'<h2 style="color:{cor}">{html.escape(titulo)} ({len(itens)})</h2>']
        if not itens:
            return ''.join(h) + f'<p class="vazio">{html.escape(vazio)}</p>'
        h.append('<ul>')
        for r in itens:
            onde = ext.provedores_curtos((streaming.get(r['serie'].lower()) or {}).get('provedores') or '', 5)
            h.append('<li><b>' + html.escape(r['serie']) + '</b> ' + ext.se_txt(r['t'], r['e']) +
                     (f" <span class=\"data\">estreia {html.escape(r['data'])}</span>" if r.get('data') else '') +
                     (f' <span class="onde">- {html.escape(onde)}</span>' if onde else '') +
                     (f" <a href=\"{html.escape(r['url'])}\">link</a>" if r.get('url') else '') + '</li>')
        h.append('</ul>')
        return ''.join(h)
    corpo = (secao('Atrasados (ja saiu, nao esta na pasta)', ext.TIPO_ATRASADO, cores.LARANJA, 'Nenhum episodio atrasado.') +
             secao('Para assistir', ext.TIPO_ASSISTIR, cores.AZUL, 'Nada na fila.') +
             secao('Estreias', ext.TIPO_FUTURO, cores.CINZA_TEXTO, 'Sem estreias conhecidas.'))
    return ('<!DOCTYPE html><html lang="pt-BR"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">'
            '<title>Controle de series</title><style>body{font-family:Segoe UI,Arial,sans-serif;margin:14px;max-width:760px;line-height:1.45}'
            'h1{font-size:20px}h2{font-size:17px;margin:20px 0 6px;border-bottom:2px solid #ccc}ul{padding-left:18px}li{margin:5px 0}'
            f'.data,.onde,.vazio{{color:{cores.CINZA_TEXTO}}}a{{color:{cores.AZUL};font-weight:bold}}</style></head><body>'
            f'<h1>Controle de series</h1><p class="vazio">Atualizado em {agora:%d/%m/%Y %H:%M}. Streaming: dados do JustWatch (via TMDB).</p>'
            f'{corpo}</body></html>')


def _gravar(caminho, conteudo):
    os.makedirs(os.path.dirname(os.path.abspath(caminho)), exist_ok=True)
    tmp = caminho + '.tmp'
    with open(tmp, 'w', encoding='utf-8', newline='') as f:
        f.write(conteudo)
    os.replace(tmp, caminho)


def destinos_arquivos(envs):
    """(caminho do painel, caminho do .ics); None se nao houver onde gravar (defina BACKUP_PASTA, PAINEL_HTML ou CALENDARIO_ICS)."""
    pasta = ext.pega_env(envs, 'BACKUP_PASTA')
    painel = ext.pega_env(envs, 'PAINEL_HTML') or (os.path.join(pasta, 'painel.html') if pasta else None)
    ics = ext.pega_env(envs, 'CALENDARIO_ICS') or (os.path.join(pasta, 'estreias.ics') if pasta else None)
    return painel, ics


def gerar_arquivos(banco, envs, linhas):
    """Grava painel.html e estreias.ics. Devolve a lista de arquivos gravados."""
    painel, ics = destinos_arquivos(envs)
    feitos = []
    if painel:
        _gravar(painel, gerar_painel_html(linhas, pdb.ler_streaming(banco)))
        feitos.append(painel)
    if ics:
        _gravar(ics, gerar_ics(linhas))
        feitos.append(ics)
    return feitos


# ------------------------------------------------------------------ uma rodada de rotinas (usada pelo agente e pela tela)
def somar_vistos_jellyfin(db, eps, ultimos):
    """Acrescenta ao 'ultimo visto' de cada serie o que o Jellyfin marcou como visto (copia no banco, renovada pelo agente a cada 10 min).
    Assim o aviso "SAIU" nao fala de um episodio que voce ja assistiu la, mesmo que o arquivo nao esteja mais (ou nunca esteve) na pasta."""
    nomes = {ext.chave_serie(e['serie']): e['serie'].lower() for e in eps}
    for k in ultimos:
        nomes.setdefault(ext.chave_serie(k), k)
    res = {k: dict(v) for k, v in (ultimos or {}).items()}
    for v in pdb.ler_jf_episodios(db).values():
        if not v.get('visto') or not v.get('temporada'):
            continue
        k = nomes.get(ext.chave_serie(v['serie']))
        if not k:
            continue
        te = (int(v['temporada']), int(v['episodio']))
        atual = res.get(k)
        if not atual or te > (atual['s'], atual['e']):
            res[k] = {'nome': atual['nome'] if atual else v['serie'], 's': te[0], 'e': te[1], 'origem': 'jellyfin'}
    return res


def levantar(L, pasta, hoje=None):
    """(banco, eps, linhas): a lista de links (Para assistir / Atrasado / Futuro) calculada do jeito de sempre.
    L = o modulo da logica (padronizar_nomes_gui), igual as abas do painel."""
    L.garantir_config(pasta)
    db = L.banco(pasta)
    eps = L.listar_biblioteca(pasta)
    ultimos = L.ler_ultimos_vistos(pasta, eps)
    try:
        ultimos = somar_vistos_jellyfin(db, eps, ultimos)
    except Exception:                                           # sem copia do Jellyfin: segue como antes
        pass
    try:
        jfp = pdb.ler_jf_proximos(db)
    except Exception:
        jfp = []
    linhas = ext.listar_links(eps, ultimos, pdb.ler_calendario(db), pdb.ler_estado(db), jfp, pdb.ler_series_info(db), hoje)
    return db, eps, linhas


def avisar_legendas_saiu(banco, envs, linhas, streams, procurar, maximo=10, enviar=None):
    """Aviso 'LEGENDA DISPONIVEL' (uma vez por episodio): episodio que ja saiu, ainda nao esta na pasta, e cuja legenda ja existe
    no Legendas.net/SubDL. NAO vale para series de streaming. procurar(serie, t, e) -> nome da fonte ou None."""
    cfg = pdb.ler_dict(banco, 'config')
    tg = telegram_cfg(envs)
    if not (_sim(cfg.get('telegram_avisos')) and _sim(cfg.get('aviso_legenda'), True) and tg):
        return ''
    streams = {x.lower() for x in (streams or ())}
    enviados = pdb.avisos_enviados(banco)
    novos, chaves, n = [], [], 0
    for r in linhas:
        if r['tipo'] != ext.TIPO_ATRASADO or r['serie'].lower() in streams:
            continue
        chave = f"legsaiu|{r['serie'].lower()}|{r['t']}|{r['e']}"
        if chave in enviados:
            continue
        if n >= maximo:
            break
        n += 1
        fonte = procurar(r['serie'], r['t'], r['e'])
        if fonte:
            novos.append((r, fonte))
            chaves.append(chave)
    if not novos:
        return ''
    pdb.marcar_avisos(banco, chaves)
    texto = 'LEGENDA DISPONIVEL\n' + '\n'.join(f"- {r['serie']} {ext.se_txt(r['t'], r['e'])} ({f})" for r, f in novos)
    try:
        (enviar or (lambda t: telegram_enviar(tg, t)))(texto)
    except ErroExterno:
        with pdb.conexao(banco) as c:
            c.executemany('DELETE FROM avisos WHERE chave = ?', [(k,) for k in chaves])
        raise
    return f'Avisos: {len(novos)} legenda(s) disponivel(is) avisada(s) pelo Telegram.'


def _procurador_legendas(L, envs, banco):
    """Devolve procurar(serie, t, e) -> 'Legendas.net'/'SubDL'/None, ou None se nao ha login nem chave no .env."""
    cred = L.legendas_serie.credenciais(envs) if getattr(L, 'legendas_serie', None) else ('', '')
    subdl = ext.subdl_cfg(envs)
    usa_ln = bool(cred[0] and cred[1])
    if not usa_ln and not subdl:
        return None
    est = {'cli': L.legendas_serie.Cliente(*cred) if usa_ln else None}
    estado = pdb.ler_estado(banco)

    def procurar(serie, t, e):
        tid = (estado.get(serie.lower()) or {}).get('tmdb')
        if est['cli']:
            try:
                tid = tid or est['cli'].achar_serie(serie)
                if tid and est['cli'].legendas_do_episodio(tid, t, e):
                    return 'Legendas.net'
            except Exception as ex:                       # login recusado / sem rede: nao insiste nesta rodada
                if '/login' in str(ex) or 'sem conexao' in str(ex):
                    est['cli'] = None
        if subdl:
            try:
                if ext.subdl_procurar(subdl, serie, tid, t, e):
                    return 'SubDL'
            except Exception:
                pass
        return None
    return procurar


def rotinas(L, pasta, envs, so=None):
    """Roda, cada uma isolada (uma falha nao derruba as outras): avisos, resumo semanal, backup, painel/.ics.
    so = conjunto opcional {'avisos','resumo','backup','arquivos'}. Devolve lista de textos para log/mensagem."""
    so = so or {'avisos', 'resumo', 'backup', 'arquivos'}
    saida = []
    db, _eps, linhas = levantar(L, pasta)
    cfg = pdb.ler_dict(db, 'config')

    def passo(nome, f):
        try:
            r = f()
            if r:
                saida.append(r)
        except Exception as e:                                  # rede fora, disco cheio... nunca derruba o programa
            saida.append(f'{nome}: falhou - {e}')
    if 'avisos' in so:
        passo('Avisos', lambda: rodar_avisos(db, envs, linhas))
    if 'avisos' in so and _sim(cfg.get('telegram_avisos')) and _sim(cfg.get('aviso_legenda'), True):
        def _legenda_saiu():
            minutos = max(5, _num(cfg.get('legenda_auto_minutos'), 30))
            ult = pdb.meta_ler(db, 'legsaiu_ultimo')
            if ult and time.time() - float(ult) < minutos * 60 - 30:
                return ''
            proc = _procurador_legendas(L, envs, db)
            if not proc:
                return ''
            pdb.meta_gravar(db, 'legsaiu_ultimo', time.time())
            streams = {x.strip().lower() for x in (cfg.get('series_streaming') or '').split('|') if x.strip()}
            return avisar_legendas_saiu(db, envs, linhas, streams, proc)
        passo('Legenda disponivel', _legenda_saiu)
    if 'resumo' in so and resumo_devido(db):
        passo('Resumo', lambda: enviar_resumo(db, envs, linhas))
    if 'backup' in so and _sim(cfg.get('backup_automatico')):
        pasta_bk = ext.pega_env(envs, 'BACKUP_PASTA')
        if not pasta_bk:
            saida.append('Backup automatico: defina BACKUP_PASTA no .env.')
        else:
            passo('Backup', lambda: (lambda a: f'Backup do banco gravado: {a}' if a else '')(
                backup_automatico(db, pasta_bk, _num(cfg.get('backup_manter'), 14))))
    if 'arquivos' in so and _sim(cfg.get('gerar_painel'), True):
        passo('Painel', lambda: (lambda f: f'Painel/calendario atualizados ({len(f)} arquivo(s)).' if f else '')(
            gerar_arquivos(db, envs, linhas)))
    if 'avisos' in so:
        pdb.limpar_avisos_antigos(db)
    return saida
