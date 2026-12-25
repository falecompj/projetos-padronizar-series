"""Abas novas do Padronizar series: 'Series' (painel por serie: proximo episodio, calendario, alertas, status),
'Estatisticas' (o que ja foi visto, uso de disco) e 'Qualidade' (episodios faltando, duplicados, ja vistos ainda no disco),
mais o dialogo de ajuste de sincronia de legenda. So tkinter da biblioteca padrao; a logica esta em padronizar_extras.py.

`app` = janela principal (.pasta, .biblioteca, .definir_alertas); `logica` = modulo padronizar_nomes_gui.
Cores pensadas para daltonismo (laranja e azul) e sempre acompanhadas de texto."""
import json
import os
import queue
import re
import threading
import webbrowser
import tkinter as tk
from datetime import datetime
from tkinter import filedialog, messagebox, ttk

import padronizar_avisos as av
import padronizar_db as pdb
import padronizar_extras as ext
from padronizar_cores import AZUL, CINZA, LARANJA, NEGRITO
FUNDO_STREAM = '#fff1b8'       # amarelo claro (seguro para daltonismo) + selo [STREAMING] + borda grossa: nunca so cor
from padronizar_ui import ajustar_colunas


def _tabela(master, colunas, altura=10, multiplo=False):
    """Treeview com barra de rolagem. colunas = [(id, titulo, largura)]. O frame fica em .quadro."""
    quadro = ttk.Frame(master)
    arv = ttk.Treeview(quadro, columns=[c[0] for c in colunas], show='headings', height=altura,
                       selectmode='extended' if multiplo else 'browse')
    for cid, titulo, larg in colunas:
        arv.heading(cid, text=titulo)
        arv.column(cid, width=larg, anchor='w')
    sb = ttk.Scrollbar(quadro, orient='vertical', command=arv.yview)
    sbx = ttk.Scrollbar(quadro, orient='horizontal', command=arv.xview)
    arv.configure(yscrollcommand=sb.set, xscrollcommand=sbx.set)
    quadro.rowconfigure(0, weight=1)
    quadro.columnconfigure(0, weight=1)
    arv.grid(row=0, column=0, sticky='nsew')
    sb.grid(row=0, column=1, sticky='ns')
    sbx.grid(row=1, column=0, sticky='ew')
    arv.larguras_base = {cid: larg for cid, _t, larg in colunas}
    arv.quadro = quadro
    arv.tag_configure('novo', foreground=LARANJA, font=NEGRITO)
    arv.tag_configure('vazio', foreground=AZUL)
    arv.tag_configure('inativa', foreground=CINZA)
    arv.tag_configure('stream', background=FUNDO_STREAM)
    return arv


def _posicionar(win, larg, alt):
    """Centraliza a janela sobre a principal e a mantem inteira na tela (fora da barra de tarefas)."""
    win.update_idletasks()
    sw, sh = win.winfo_screenwidth(), win.winfo_screenheight()
    larg, alt = min(larg, sw - 40), min(alt, sh - 140)
    try:
        pai = win.master.winfo_toplevel()
        x = pai.winfo_rootx() + (pai.winfo_width() - larg) // 2
        y = pai.winfo_rooty() + (pai.winfo_height() - alt) // 2
    except tk.TclError:
        x, y = (sw - larg) // 2, (sh - alt) // 2
    x, y = max(0, min(x, sw - larg)), max(0, min(y, sh - alt - 100))
    win.geometry(f'{larg}x{alt}+{x}+{y}')


class _Base(ttk.Frame):
    def __init__(self, master, app, logica):
        super().__init__(master)
        self.app = app
        self.logica = logica
        self.var_msg = tk.StringVar()

    @property
    def db(self):
        self.logica.garantir_config(self.app.pasta)
        return self.logica.banco(self.app.pasta)

    def _ler_lista(self, chave):
        """Conjunto (minusculas) guardado na config do banco, separado por '|' (ex.: series_streaming, series_ativas)."""
        try:
            txt = pdb.ler_dict(self.db, 'config').get(chave) or ''
        except (OSError, ValueError):
            return set()
        return {x.strip().lower() for x in txt.split('|') if x.strip()}

    def rodape(self):
        ttk.Label(self, textvariable=self.var_msg, anchor='w', padding=(10, 4), wraplength=950).pack(fill='x')

    def envs(self):
        return self.logica.env_dicts(self.app.pasta)

    def recarregar(self):
        pass


class JanelaElenco(tk.Toplevel):
    """Elenco de uma serie e ficha de cada artista (TMDB), consultados so quando voce abre a janela. Nada e gravado."""

    def __init__(self, pai, app, logica, nome, tid, chave, no_controle):
        super().__init__(pai)
        self.chave, self.no_controle, self.elenco, self.fichas, self._foto = chave, no_controle, [], {}, None
        self.title(f'Elenco - {nome}')
        self.transient(pai.winfo_toplevel())
        _posicionar(self, 980, 640)
        try:
            ico = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'icone.ico')
            if os.path.exists(ico):
                self.iconbitmap(ico)
        except tk.TclError:
            pass
        ttk.Label(self, text=nome, font=('Segoe UI', 12, 'bold'), padding=(10, 8, 10, 0)).pack(anchor='w')
        topo = ttk.Frame(self, padding=(10, 4))
        topo.pack(fill='x')
        ttk.Label(topo, text='Filtrar:').pack(side='left')
        self.var_f = tk.StringVar()
        ttk.Entry(topo, textvariable=self.var_f, width=28).pack(side='left', padx=6)
        self.var_f.trace_add('write', lambda *_: self.listar())
        self.var_msg = tk.StringVar()
        ttk.Label(topo, textvariable=self.var_msg).pack(side='left', padx=10)
        meio = ttk.Frame(self, padding=(10, 0))
        meio.pack(fill='both', expand=True)
        esq = ttk.LabelFrame(meio, text='Elenco (clique para ver a ficha)', padding=4)
        esq.pack(side='left', fill='y')
        self.lista = tk.Listbox(esq, width=44, exportselection=False, font=('Segoe UI', 10))
        sb = ttk.Scrollbar(esq, orient='vertical', command=self.lista.yview)
        self.lista.configure(yscrollcommand=sb.set)
        self.lista.pack(side='left', fill='y', expand=True)
        sb.pack(side='right', fill='y')
        self.lista.bind('<<ListboxSelect>>', self.mostrar)
        dire = ttk.LabelFrame(meio, text='Ficha', padding=6)
        dire.pack(side='left', fill='both', expand=True, padx=(10, 0))
        cab = ttk.Frame(dire)
        cab.pack(fill='x')
        self.foto = tk.Label(cab, borderwidth=0)
        self.foto.pack(side='left', padx=(0, 10))
        self.var_cab = tk.StringVar()
        ttk.Label(cab, textvariable=self.var_cab, justify='left', wraplength=520).pack(side='left', anchor='n')
        self.redes = ttk.Frame(dire)
        self.redes.pack(fill='x', pady=(6, 2))
        self.texto = tk.Text(dire, wrap='word', height=14, font=('Segoe UI', 10), borderwidth=0, state='disabled')
        self.texto.pack(fill='both', expand=True)
        ttk.Button(self, text='Fechar', command=self.destroy).pack(anchor='e', padx=10, pady=8)
        self._tid, self._chave_api = tid, chave
        self.after(50, self.carregar)

    def _espera(self, ligar):
        self.config(cursor='watch' if ligar else '')
        self.update_idletasks()

    def carregar(self):
        self._espera(True)
        try:
            self.elenco = ext.tmdb_elenco(self._tid, self._chave_api)
        except Exception as e:
            self.var_msg.set(f'TMDB indisponivel: {e}')
            return
        finally:
            self._espera(False)
        self.listar()

    def listar(self):
        alvo = self.var_f.get().strip().lower()
        self._vis = [p for p in self.elenco if alvo in p['nome'].lower() or alvo in p['personagem'].lower()]
        self.lista.delete(0, 'end')
        for p in self._vis:
            self.lista.insert('end', p['nome'] + (f"  -  {p['personagem']}" if p['personagem'] else '') +
                              (f"  ({p['episodios']} ep)" if p['episodios'] else ''))
        self.var_msg.set(f'{len(self._vis)} de {len(self.elenco)} artista(s).' if self.elenco else 'Sem elenco no TMDB para esta serie.')

    def _escrever(self, txt):
        self.texto.configure(state='normal')
        self.texto.delete('1.0', 'end')
        self.texto.insert('1.0', txt)
        self.texto.configure(state='disabled')

    def mostrar(self, _e=None):
        s = self.lista.curselection()
        if not s:
            return
        p = self._vis[s[0]]
        if p['id'] not in self.fichas:
            self._espera(True)
            try:
                self.fichas[p['id']] = ext.tmdb_pessoa(p['id'], self._chave_api)
            except Exception as e:
                self.var_msg.set(f'Nao consegui a ficha: {e}')
                return
            finally:
                self._espera(False)
        f = self.fichas[p['id']]
        linhas = [f['nome'] or p['nome']]
        if f['tambem']:
            linhas.append('Tambem conhecido(a) como: ' + f['tambem'])
        if f['nascimento']:
            linhas.append(f"Nascimento: {ext.data_br(f['nascimento'])}" + (f"  ({f['idade']} anos)" if f['idade'] != '' and not f['falecimento'] else '')
                          + (f"  -  {f['local']}" if f['local'] else ''))
        if f['falecimento']:
            linhas.append(f"Falecimento: {ext.data_br(f['falecimento'])}" + (f"  (aos {f['idade']} anos)" if f['idade'] != '' else ''))
        if f['area']:
            linhas.append('Area: ' + f['area'])
        self.var_cab.set('\n'.join(linhas))
        self._poster(f['foto'])
        for w in self.redes.winfo_children():
            w.destroy()
        for rotulo, url in f['redes']:
            ttk.Button(self.redes, text=rotulo, command=lambda u=url: webbrowser.open(u)).pack(side='left', padx=(0, 4))
        if not f['redes']:
            ttk.Label(self.redes, text='Sem redes sociais cadastradas no TMDB.').pack(side='left')
        bio = f['bio'] or 'Sem biografia no TMDB.'
        obras = []
        for t in f['trabalhos'][:25]:
            marca = '   <-- no seu controle' if ext.chave_serie(t['nome']) in self.no_controle else ''
            obras.append(f"{t['ano'] or '----'}  {t['nome']}" + (f"  como {t['personagem']}" if t['personagem'] else '')
                         + (f"  ({t['episodios']} ep)" if t['episodios'] else '') + marca)
        self._escrever(bio + '\n\nSeries (mais recentes primeiro):\n' + ('\n'.join(obras) if obras else 'Nenhuma serie listada.'))

    def _poster(self, caminho):
        self._foto = None
        self.foto.configure(image='')
        if not caminho:
            return
        try:
            import base64
            import io as _io
            from PIL import Image
            img = Image.open(_io.BytesIO(ext._http_bytes('https://image.tmdb.org/t/p/w185' + caminho, timeout=20))).convert('RGB')
            img = img.resize((92, max(1, round(img.height * 92 / img.width))))
            b = _io.BytesIO()
            img.save(b, format='PNG')
            self._foto = tk.PhotoImage(data=base64.b64encode(b.getvalue()))
            self.foto.configure(image=self._foto)
        except Exception:
            pass                                          # sem Pillow ou sem foto: a ficha segue sem a imagem


def abrir_elenco(aba, nome):
    """Abre o elenco da serie `nome` (aba = aba que chamou). Mostra aviso se faltar a chave do TMDB."""
    chave = ext.tmdb_chave(aba.envs())
    if not chave:
        messagebox.showinfo('Elenco', 'Defina TMDB_API_KEY no .env para consultar o elenco.')
        return
    aba.config(cursor='watch')
    aba.update_idletasks()
    try:
        db = aba.db
        cal = pdb.ler_calendario(db)
        tid = ext.tmdb_id_da_serie(nome, pdb.ler_estado(db), cal, chave)
        with pdb.conexao(db) as c:
            no_controle = {ext.chave_serie(r['serie']) for r in c.execute('SELECT serie FROM grupos WHERE ativo = 1')}
    except Exception as e:
        messagebox.showerror('Elenco', f'Nao consegui consultar o TMDB: {e}')
        return
    finally:
        aba.config(cursor='')
    if not tid:
        messagebox.showinfo('Elenco', f'Nao achei "{nome}" no TMDB.')
        return
    JanelaElenco(aba, aba.app, aba.logica, nome, tid, chave, no_controle)


def abrir_no_tmdb(aba, nome):
    """Abre a pagina da serie no site do TMDB (usa o ID ja guardado; so consulta o TMDB se ainda nao houver)."""
    aba.config(cursor='watch')
    aba.update_idletasks()
    try:
        db = aba.db
        tid = ext.tmdb_id_da_serie(nome, pdb.ler_estado(db), pdb.ler_calendario(db), ext.tmdb_chave(aba.envs()))
    except Exception as e:
        messagebox.showerror('TMDB', f'Nao consegui consultar o TMDB: {e}')
        return
    finally:
        aba.config(cursor='')
    if not tid:
        messagebox.showinfo('TMDB', f'Nao achei "{nome}" no TMDB (sem ID guardado' + ('' if ext.tmdb_chave(aba.envs()) else ' e sem TMDB_API_KEY no .env') + ').')
        return
    webbrowser.open(f'https://www.themoviedb.org/tv/{tid}?language=pt-BR')


def _tmdb_credenciais(aba, conectar=False):
    """(chave, token_usuario, sessao, conta) da sua conta do TMDB; conectar=True faz o passo de autorizacao se faltar."""
    envs = aba.envs()
    chave = ext.tmdb_chave(envs)
    if not chave:
        raise ext.ErroExterno('defina TMDB_API_KEY no .env')
    cfg = pdb.ler_dict(aba.db, 'config')
    tok = cfg.get('tmdb_user_token') or ''
    if not tok:
        if not conectar:
            return chave, '', '', ''
        app_tok = ext.tmdb_token_app(envs)
        if not app_tok:
            raise ext.ErroExterno('para conectar a conta, ponha o "Token de Leitura da API" (comeca com eyJ) em TMDB_READ_TOKEN no .env')
        try:
            rt, url = ext.tmdb_conta_pedir(app_tok)
        except ext.ErroExterno as e:
            if '401' in str(e):
                raise ext.ErroExterno('o TMDB recusou o token (401). Confira TMDB_READ_TOKEN no .env: tem de ser o "Token de Acesso de Leitura da API" '
                                      '(o texto longo que comeca com eyJ), copiado inteiro, sem aspas nem espacos. Depois feche e abra o programa.')
            raise
        webbrowser.open(url)
        messagebox.showinfo('Conectar conta do TMDB', 'O navegador abriu a pagina do TMDB.\n\n1) Entre na sua conta e clique em "Approve" (Aprovar).\n'
                            '2) Volte aqui e clique em OK.')
        tok = ext.tmdb_conta_confirmar(app_tok, rt)
        pdb.gravar_config(aba.db, 'tmdb_user_token', tok)
        pdb.gravar_config(aba.db, 'tmdb_sessao', '')
    sess, conta = cfg.get('tmdb_sessao') or '', cfg.get('tmdb_conta') or ''
    if not sess or not conta:
        sess, conta = ext.tmdb_conta_sessao(chave, tok)
        pdb.gravar_config(aba.db, 'tmdb_sessao', sess)
        pdb.gravar_config(aba.db, 'tmdb_conta', conta)
    return chave, tok, sess, conta


def dialogo_tmdb_conta(aba, r):
    """Janela 'Minha conta do TMDB' para a serie `r` (linha do painel): favorita, watchlist, nota e listas por grupo."""
    nome = r['serie']
    try:
        db = aba.db
        tid = ext.tmdb_id_da_serie(nome, pdb.ler_estado(db), pdb.ler_calendario(db), ext.tmdb_chave(aba.envs()))
    except Exception as e:
        messagebox.showerror('TMDB', f'Nao consegui consultar o TMDB: {e}')
        return
    if not tid:
        messagebox.showinfo('TMDB', f'Nao achei "{nome}" no TMDB.')
        return
    win = tk.Toplevel(aba)
    win.title('Minha conta do TMDB - ' + nome)
    win.transient(aba.winfo_toplevel())
    try:
        ico = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'icone.ico')
        if os.path.exists(ico):
            win.iconbitmap(ico)
    except tk.TclError:
        pass
    ttk.Label(win, text=nome, font=('Segoe UI', 11, 'bold'), padding=(12, 10, 12, 2)).pack(anchor='w')
    var_conta = tk.StringVar()
    ttk.Label(win, textvariable=var_conta, padding=(12, 0, 12, 6)).pack(anchor='w')
    quadro = ttk.Frame(win, padding=(12, 0))
    quadro.pack(fill='x')
    v_fav, v_wl, v_nota = tk.BooleanVar(), tk.BooleanVar(), tk.StringVar(value='sem nota')
    ttk.Checkbutton(quadro, text='Favorita', variable=v_fav).grid(row=0, column=0, sticky='w', pady=2)
    ttk.Checkbutton(quadro, text='Watchlist (quero assistir)', variable=v_wl).grid(row=1, column=0, sticky='w', pady=2)
    ttk.Label(quadro, text='Minha nota:').grid(row=2, column=0, sticky='w', pady=2)
    ttk.Combobox(quadro, textvariable=v_nota, state='readonly', width=10,
                 values=['sem nota'] + [str(n) for n in range(10, 0, -1)]).grid(row=2, column=1, sticky='w', padx=6)
    ttk.Separator(quadro).grid(row=3, column=0, columnspan=2, sticky='ew', pady=8)
    lista_grupo, lista_stream = f"Controle - {r['grupo']}", 'Controle - Streaming'
    eh_stream = r['serie'].lower() in aba._ler_lista('series_streaming')
    v_lg, v_ls = tk.BooleanVar(), tk.BooleanVar()
    ttk.Checkbutton(quadro, text=f'Adicionar a lista "{lista_grupo}"', variable=v_lg).grid(row=4, column=0, columnspan=2, sticky='w', pady=2)
    ttk.Checkbutton(quadro, text=f'Adicionar a lista "{lista_stream}"', variable=v_ls).grid(row=5, column=0, columnspan=2, sticky='w', pady=2)
    v_ls.set(eh_stream)
    ttk.Label(win, text='As listas sao criadas (privadas) na primeira vez. Desmarcar uma lista nao tira a serie dela.',
              padding=(12, 4), wraplength=380, foreground='#555555').pack(anchor='w')
    msg = tk.StringVar()
    ttk.Label(win, textvariable=msg, padding=(12, 2), wraplength=380).pack(anchor='w')
    bt = ttk.Frame(win, padding=12)
    bt.pack(fill='x')
    cred = {}

    def conectar(ja_tenta=False):
        aba.config(cursor='watch')
        win.update_idletasks()
        try:
            cred['v'] = _tmdb_credenciais(aba, conectar=True)
            _, _, sess, _ = cred['v']
            est = ext.tmdb_estado_serie(cred['v'][0], sess, tid)
            v_fav.set(est['favorito'])
            v_wl.set(est['watchlist'])
            v_nota.set(str(int(round(est['nota']))) if est['nota'] else 'sem nota')
            var_conta.set('Conta conectada.')
            btn_ap.state(['!disabled'])
            btn_con.pack_forget()
        except Exception as e:
            msg.set(f'Nao deu certo: {e}')
        finally:
            aba.config(cursor='')

    def aplicar():
        if 'v' not in cred:
            return
        chave, tok, sess, conta = cred['v']
        feitos = []
        try:
            est = ext.tmdb_estado_serie(chave, sess, tid)
            if v_fav.get() != est['favorito']:
                ext.tmdb_marcar(chave, sess, conta, tid, 'favorite', v_fav.get())
                feitos.append('favorita ' + ('sim' if v_fav.get() else 'nao'))
            if v_wl.get() != est['watchlist']:
                ext.tmdb_marcar(chave, sess, conta, tid, 'watchlist', v_wl.get())
                feitos.append('watchlist ' + ('sim' if v_wl.get() else 'nao'))
            nota = None if v_nota.get() == 'sem nota' else float(v_nota.get())
            if nota != est['nota']:
                ext.tmdb_dar_nota(chave, sess, tid, nota)
                feitos.append('nota ' + (str(int(nota)) if nota else 'removida'))
            listas = pdb.ler_dict(aba.db, 'config').get('tmdb_listas') or '{}'
            try:
                listas = json.loads(listas)
            except ValueError:
                listas = {}
            for marcado, nome_lista in ((v_lg.get(), lista_grupo), (v_ls.get(), lista_stream)):
                if not marcado:
                    continue
                if nome_lista not in listas:
                    listas[nome_lista] = ext.tmdb_lista_criar(tok, nome_lista)
                    pdb.gravar_config(aba.db, 'tmdb_listas', json.dumps(listas))
                ext.tmdb_lista_add(tok, listas[nome_lista], [tid])
                feitos.append(f'na lista "{nome_lista}"')
            msg.set('Feito: ' + ', '.join(feitos) + '.' if feitos else 'Nada mudou.')
        except Exception as e:
            msg.set(f'Erro: {e}' + ('  (feito antes do erro: ' + ', '.join(feitos) + ')' if feitos else ''))

    btn_con = ttk.Button(bt, text='Conectar conta do TMDB...', command=conectar)
    btn_ap = ttk.Button(bt, text='Aplicar', command=aplicar)
    btn_ap.pack(side='left')
    btn_ap.state(['disabled'])
    ttk.Button(bt, text='Fechar', command=win.destroy).pack(side='left', padx=6)
    ttk.Button(bt, text='Abrir no TMDB', command=lambda: webbrowser.open(f'https://www.themoviedb.org/tv/{tid}?language=pt-BR')).pack(side='left')
    try:
        cred['v'] = _tmdb_credenciais(aba)
    except Exception as e:
        cred['v'] = ('', '', '', '')
        msg.set(f'{e}')
    if cred['v'][1]:
        var_conta.set('Lendo a sua conta...')
        win.after(50, conectar)
    else:
        cred.pop('v', None)
        var_conta.set('Conta ainda nao conectada.')
        btn_con.pack(side='left', padx=6)
    win.bind('<Escape>', lambda e: win.destroy())
    _posicionar(win, 430, 400)


# ====================================================================== aba Series
class AbaSeries(_Base):
    """Uma linha por serie: ultimo visto, proximo a assistir, quantos na fila, o que falta, proximo lancamento (TMDB)
    e alertas (episodio novo sem arquivo, fila vazia). Status e observacao de cada serie."""

    def __init__(self, master, app, logica):
        super().__init__(master, app, logica)
        self.linhas = []
        self.por_iid = {}
        self.fila = queue.Queue()
        self.ocupado = False
        self._auto_feito = False
        self.var_status = tk.StringVar(value='acompanhando')
        self.var_obs = tk.StringVar()
        self.var_nome = tk.StringVar()

        barra = ttk.Frame(self, padding=(10, 10, 10, 4))
        barra.pack(fill='x')
        ttk.Button(barra, text='Atualizar', command=self.recarregar).pack(side='left')
        self.btn_cal = ttk.Button(barra, text='Atualizar calendario (TMDB)', command=lambda: self.atualizar_calendario())
        self.btn_cal.pack(side='left', padx=6)
        ttk.Button(barra, text='Exportar calendario (.ics)...', command=self.exportar_ics).pack(side='left')
        ttk.Button(barra, text='Adicionar series...', command=self.adicionar_series).pack(side='left', padx=6)
        ttk.Button(barra, text='Adicionar por ID do TMDB...', command=self.adicionar_por_id).pack(side='left')
        ttk.Button(barra, text='Mudar grupo...', command=self.mudar_grupo).pack(side='left', padx=6)
        barra2 = ttk.Frame(self, padding=(10, 0, 10, 2))             # 2a linha: a barra numa linha so passava da largura da janela
        barra2.pack(fill='x')
        ttk.Button(barra2, text='Marcar visto (streaming)...', command=self.marcar_streaming).pack(side='left')
        ttk.Button(barra2, text='Definir quais sao streaming...', command=lambda: self.app.aba_streaming.definir_streaming()).pack(side='left', padx=6)
        ttk.Button(barra2, text='Todas em exibicao', command=self.todas_em_exibicao).pack(side='left')
        ttk.Button(barra2, text='Elenco...', command=self.ver_elenco).pack(side='left', padx=6)
        ttk.Button(barra2, text='Abrir no TMDB', command=self.ver_tmdb).pack(side='left', padx=(0, 6))
        ttk.Button(barra2, text='Minha conta TMDB...', command=self.conta_tmdb).pack(side='left', padx=(0, 6))
        ttk.Button(barra2, text='Remover serie...', command=self.remover_serie).pack(side='left')
        barra3 = ttk.Frame(self, padding=(10, 2, 10, 2))
        barra3.pack(fill='x')
        self.var_modo = tk.StringVar(value='cartoes')
        ttk.Label(barra3, text='Ver como:').pack(side='left', padx=(0, 2))
        ttk.Radiobutton(barra3, text='Cartoes', variable=self.var_modo, value='cartoes', command=self.trocar_modo).pack(side='left')
        ttk.Radiobutton(barra3, text='Tabela', variable=self.var_modo, value='tabela', command=self.trocar_modo).pack(side='left', padx=(4, 0))
        self.var_ajusta = tk.BooleanVar(value=True)
        ttk.Checkbutton(barra3, text='Ajustar colunas a janela', variable=self.var_ajusta, command=self.ajustar).pack(side='left', padx=(10, 0))
        self.var_alertas = tk.StringVar()
        ttk.Label(barra3, textvariable=self.var_alertas, font=('Segoe UI', 10, 'bold')).pack(side='left', padx=14)
        self._montando_cat, self._cat_inicial, self.vis = True, False, []
        self.abas_cat = ttk.Notebook(self)                      # uma aba por categoria: Para assistir, Em dia, Encerradas, Pausadas, Todas
        self.abas_cat.pack(fill='x', padx=10, pady=(4, 0))
        for _ in range(len(ext.CATEGORIAS) + 1):
            self.abas_cat.add(ttk.Frame(self.abas_cat, height=1), text='')
        self.abas_cat.bind('<<NotebookTabChanged>>', lambda e: None if self._montando_cat else self._exibir(topo=True))
        self._montando_cat = False
        ttk.Label(self, text='Laranja = episodio novo que saiu e nao esta na pasta; azul = nada na fila para assistir; cinza = serie pausada/'
                             'abandonada/finalizada (fica fora dos alertas, do calendario e da busca automatica de legendas).',
                  padding=(10, 0), wraplength=950).pack(fill='x')

        quadro = ttk.Frame(self, padding=(10, 6))
        quadro.pack(fill='both', expand=True)
        self.arv = _tabela(quadro, [('serie', 'Serie', 190), ('cat', 'Categoria', 110), ('grupo', 'Grupo', 85), ('status', 'Status', 90),
                                    ('visto', 'Ultimo visto', 85), ('prox', 'Proximo a ver', 90), ('fila', 'Na fila', 50),
                                    ('falta', 'Faltando', 130), ('lanca', 'Proximo lancamento', 180), ('onde', 'Onde assistir', 230), ('alerta', 'Alerta', 300)], 14)
        self.arv.bind('<<TreeviewSelect>>', self.selecionar)
        self.arv.bind('<Configure>', lambda e: self.ajustar())
        self._montar_area_cartoes(quadro)
        self.trocar_modo()

        f = ttk.LabelFrame(self, text='Serie selecionada', padding=8)
        f.pack(fill='x', padx=10, pady=(0, 4))
        ttk.Label(f, textvariable=self.var_nome, font=('Segoe UI', 10, 'bold'), width=28).pack(side='left')
        ttk.Label(f, text='Status:').pack(side='left')
        ttk.Combobox(f, textvariable=self.var_status, values=pdb.STATUS_SERIE, state='readonly', width=15).pack(side='left', padx=4)
        ttk.Label(f, text='Observacao:').pack(side='left', padx=(8, 0))
        ttk.Entry(f, textvariable=self.var_obs, width=34).pack(side='left', padx=4, fill='x', expand=True)
        self.var_stream_aba = tk.BooleanVar(value=False)
        ttk.Checkbutton(f, text='Vejo por streaming', variable=self.var_stream_aba).pack(side='left', padx=(8, 0))
        self.var_ativa = tk.BooleanVar(value=False)
        ttk.Checkbutton(f, text='Em exibicao (ignorar "encerrada")', variable=self.var_ativa).pack(side='left', padx=(8, 0))
        ttk.Button(f, text='Salvar', command=self.salvar, style='Destaque.TButton').pack(side='left', padx=6)
        self.rodape()

    # ---- series que o TMDB marca como encerradas mas continuam no ar (lista manual, guardada na config do banco)
    def _ler_lista(self, chave):
        try:
            txt = pdb.ler_dict(self.db, 'config').get(chave) or ''
        except (OSError, ValueError):
            return set()
        return {x.strip().lower() for x in txt.split('|') if x.strip()}

    def _ler_ativas(self):
        return self._ler_lista('series_ativas')

    def _gravar_ativas(self, conj):
        pdb.gravar_config(self.db, 'series_ativas', '|'.join(sorted(conj)))

    def marcar_streaming(self):
        """Marca episodios/temporadas como vistos sem precisar de arquivo (series vistas por streaming).
        O 'ultimo visto' e uma posicao: marcar um episodio = ter visto tudo ate ele."""
        sel = self.arv.selection()
        if not sel or sel[0] not in self.por_iid:
            messagebox.showinfo('Marcar visto', 'Selecione uma serie (clique no cartao ou na linha).')
            return
        r = self.por_iid[sel[0]]
        nome, db = r['serie'], self.db
        chave_tmdb = ext.tmdb_chave(self.envs())
        cal = pdb.ler_calendario(db).get(r['chave']) or {}
        pos = {'vt': (r['visto']['s'], r['visto']['e']) if r['visto'] else (0, 0)}
        temporadas = []
        if chave_tmdb:
            self.config(cursor='watch')
            self.update_idletasks()
            try:
                tid = ext.tmdb_id_da_serie(nome, pdb.ler_estado(db), {r['chave']: cal}, chave_tmdb)
                temporadas = ext.tmdb_temporadas(tid, chave_tmdb) if tid else []
            except Exception as ex:                      # rede/TMDB: segue so com o campo manual
                self.var_msg.set(f'TMDB indisponivel: {ex}')
            finally:
                self.config(cursor='')
        if temporadas:                                   # guarda o numero de episodios por temporada (usado na aba Streaming)
            try:
                pdb.gravar_config(db, 'temporadas_' + r['chave'], json.dumps({str(t['t']): len(t['eps']) for t in temporadas}))
            except (OSError, ValueError):
                pass
            try:
                self.app.aba_streaming.recarregar()
            except Exception:
                pass
        hoje = datetime.now().strftime('%Y-%m-%d')
        lancados = {t['t']: [e for e, d in t['eps'] if d and d <= hoje] for t in temporadas}

        win = tk.Toplevel(self)
        win.title('Marcar episodios vistos')
        _posicionar(win, 720, 560)
        win.transient(self.winfo_toplevel())
        try:
            ico = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'icone.ico')
            if os.path.exists(ico):
                win.iconbitmap(ico)
        except tk.TclError:
            pass
        ttk.Label(win, text=nome, font=('Segoe UI', 11, 'bold'), padding=(10, 8, 10, 0)).pack(anchor='w')
        var_pos = tk.StringVar()
        ttk.Label(win, textvariable=var_pos, padding=(10, 0)).pack(anchor='w')
        meio = ttk.Frame(win, padding=10)
        meio.pack(fill='both', expand=True)
        esq = ttk.LabelFrame(meio, text='Temporadas', padding=4)
        esq.pack(side='left', fill='y')
        lista_t = tk.Listbox(esq, width=26, exportselection=False, font=('Segoe UI', 10))
        lista_t.pack(fill='y', expand=True)
        dir_ = ttk.LabelFrame(meio, text='Episodios da temporada', padding=4)
        dir_.pack(side='left', fill='both', expand=True, padx=(10, 0))
        lista_e = tk.Listbox(dir_, exportselection=False, font=('Segoe UI', 10))
        sb = ttk.Scrollbar(dir_, orient='vertical', command=lista_e.yview)
        lista_e.configure(yscrollcommand=sb.set)
        lista_e.pack(side='left', fill='both', expand=True)
        sb.pack(side='right', fill='y')
        var_cont = tk.BooleanVar(value=True)
        ttk.Checkbutton(win, text='Contar nas estatisticas do mes (desmarque so para atualizar a posicao)', variable=var_cont).pack(anchor='w', padx=10)
        var_tirar = tk.BooleanVar(value=True)
        ttk.Checkbutton(win, text='Ao desmarcar/voltar, remover tambem das estatisticas as marcacoes feitas aqui (streaming)',
                        variable=var_tirar).pack(anchor='w', padx=10)
        var_stream = tk.BooleanVar(value=r['chave'] in self._ler_lista('series_streaming'))
        ttk.Checkbutton(win, text='Vejo esta serie por streaming (sem arquivos): nao alertar "sem episodio na fila"',
                        variable=var_stream).pack(anchor='w', padx=10)
        var_r = tk.StringVar()
        ttk.Label(win, textvariable=var_r, padding=(10, 4), wraplength=680).pack(anchor='w')
        if not temporadas:
            var_r.set('Sem lista de temporadas do TMDB (falta chave, internet ou serie nao encontrada). Use o campo SxxEyy abaixo.')

        def visto(t, e):
            return (t, e) <= pos['vt']

        def desenhar():
            vt = pos['vt']
            var_pos.set('Ultimo visto: ' + (ext.se_txt(*vt) if vt != (0, 0) else '-'))
            atual = lista_t.curselection()
            lista_t.delete(0, 'end')
            for t in temporadas:
                lanc = lancados.get(t['t'], [])
                vistos = sum(1 for e in lanc if visto(t['t'], e))
                marca = '[X]' if lanc and vistos == len(lanc) else ('[~]' if vistos else '[ ]')
                lista_t.insert('end', f"{marca} Temporada {t['t']}  ({vistos}/{len(lanc)})")
            if atual:
                lista_t.selection_set(atual[0])
            ep_sel()

        def ep_sel(_e=None):
            s = lista_t.curselection()
            ant = lista_e.curselection()
            lista_e.delete(0, 'end')
            if not s:
                return
            t = temporadas[s[0]]
            for e, d in t['eps']:
                marca = '[X]' if visto(t['t'], e) else '[ ]'
                futuro = '' if d and d <= hoje else ('   (ainda nao lancado)' if d else '   (sem data)')
                lista_e.insert('end', f"{marca} {ext.se_txt(t['t'], e)}   {ext.data_br(d) if d else ''}{futuro}")
            if ant:
                lista_e.selection_set(ant[0])

        def gravar(t, e, contar_de=None):
            """Grava a posicao (t,e). Para as estatisticas, cria uma linha por episodio lancado entre a posicao antiga e a nova."""
            antigo = pos['vt']
            try:
                pdb.backup_tabela(db, 'ultimos_vistos')
                if (t, e) == (0, 0):
                    pdb.salvar_linha(db, 'ultimos_vistos', nome, 'S00E00', 0, None)
                else:
                    pdb.salvar_linha(db, 'ultimos_vistos', nome, f'S{t:02d}E{e:02d}', 1, None)
                novos = 0
                if var_tirar.get() and (t, e) < antigo:
                    with pdb.conexao(db) as c:
                        c.execute("DELETE FROM assistidas WHERE lower(serie)=? AND arquivo='(streaming)' "
                                  "AND (temporada > ? OR (temporada = ? AND episodio > ?))", (nome.lower(), t, t, e))
                if var_cont.get() and (t, e) > antigo:
                    alvo = [(tt['t'], ee) for tt in temporadas for ee, d in tt['eps']
                            if d and d <= hoje and antigo < (tt['t'], ee) <= (t, e)] or [(t, e)]
                    with pdb.conexao(db) as c:
                        ja = {(a, b) for a, b in c.execute('SELECT temporada, episodio FROM assistidas WHERE lower(serie)=?', (nome.lower(),))}
                    for a, b in alvo:
                        if (a, b) not in ja:
                            pdb.registrar_assistidas(db, nome, a, b, [('(streaming)', '(streaming)')])
                            novos += 1
                fl = self._ler_lista('series_streaming')
                (fl.add if var_stream.get() else fl.discard)(r['chave'])
                pdb.gravar_config(db, 'series_streaming', '|'.join(sorted(fl)))
            except (OSError, ValueError) as ex:
                var_r.set(f'Nao gravou: {ex}')
                return
            pos['vt'] = (t, e)
            self.recarregar()
            try:
                self.app.aba_streaming.recarregar()
            except Exception:
                pass
            var_r.set(f'{nome}: posicao agora em {ext.se_txt(t, e) if (t, e) != (0, 0) else "nada visto"}.')
            desenhar()

        def temporada_vista():
            s = lista_t.curselection()
            if not s:
                var_r.set('Selecione uma temporada.')
                return
            t = temporadas[s[0]]['t']
            lanc = lancados.get(t, [])
            if not lanc:
                var_r.set(f'A temporada {t} ainda nao tem episodio lancado.')
                return
            gravar(t, max(lanc))

        def ate_episodio():
            s, se = lista_t.curselection(), lista_e.curselection()
            if not s or not se:
                var_r.set('Selecione a temporada e o episodio.')
                return
            t = temporadas[s[0]]
            e = t['eps'][se[0]][0]
            if e not in lancados.get(t['t'], []):
                var_r.set('Esse episodio ainda nao foi lancado.')
                return
            gravar(t['t'], e)

        def voltar_antes():
            s, se = lista_t.curselection(), lista_e.curselection()
            if not s or not se:
                var_r.set('Selecione a temporada e o episodio.')
                return
            t = temporadas[s[0]]['t']
            e = temporadas[s[0]]['eps'][se[0]][0]
            gravar(t, e - 1) if e > 1 else gravar(t - 1 if t > 1 else 0, max(lancados.get(t - 1, [0])) if t > 1 else 0)

        def desmarcar_temporada():
            s = lista_t.curselection()
            if not s:
                var_r.set('Selecione a temporada que quer desmarcar.')
                return
            t = temporadas[s[0]]['t']
            ant = max(lancados.get(t - 1, [0])) if t > 1 else 0
            gravar(t - 1 if t > 1 else 0, ant)

        def ate_ultimo():
            todos = [(t, e) for t, es in lancados.items() for e in es]
            if todos:
                gravar(*max(todos))
            elif cal.get('ult_t') is not None:
                gravar(cal['ult_t'], cal['ult_e'])
            else:
                var_r.set('Sem dado de lancamento: use "Atualizar calendario (TMDB)".')

        lista_t.bind('<<ListboxSelect>>', ep_sel)
        b1 = ttk.Frame(win, padding=(10, 0))
        b1.pack(fill='x')
        ttk.Button(b1, text='Marcar temporada como vista', command=temporada_vista).pack(side='left')
        ttk.Button(b1, text='Marcar ate o episodio selecionado', command=ate_episodio).pack(side='left', padx=6)
        ttk.Button(b1, text='Voltar para antes do selecionado', command=voltar_antes).pack(side='left')
        b2 = ttk.Frame(win, padding=10)
        b2.pack(fill='x')
        ttk.Button(b2, text='Marcar ate o ultimo lancado', command=ate_ultimo).pack(side='left')
        ttk.Button(b2, text='Desmarcar temporada', command=desmarcar_temporada).pack(side='left', padx=6)
        ttk.Label(b2, text='   Ou digite:').pack(side='left')
        var_ep = tk.StringVar(value=ext.se_txt(pos['vt'][0], pos['vt'][1] + 1) if pos['vt'] != (0, 0) else 'S01E01')
        ttk.Entry(b2, textvariable=var_ep, width=9).pack(side='left', padx=4)

        def manual():
            m = re.match(r'^\s*S(\d{1,2})E(\d{1,3})\s*$', var_ep.get(), re.I)
            if not m:
                var_r.set('Escreva no formato S01E05.')
                return
            gravar(int(m.group(1)), int(m.group(2)))

        ttk.Button(b2, text='Marcar', command=manual).pack(side='left')

        def copiar_para_campo(_e=None):
            # o campo "digite" acompanha o episodio clicado, para o botao Marcar nao usar um valor antigo
            s_t, s_e = lista_t.curselection(), lista_e.curselection()
            if s_t and s_e:
                var_ep.set(ext.se_txt(temporadas[s_t[0]]['t'], temporadas[s_t[0]]['eps'][s_e[0]][0]))

        lista_e.bind('<<ListboxSelect>>', copiar_para_campo)
        ttk.Button(b2, text='Fechar', command=win.destroy).pack(side='right')
        desenhar()
        if temporadas:
            vt_t = pos['vt'][0]
            idx = next((i for i, t in enumerate(temporadas) if t['t'] >= max(vt_t, 1)), 0)
            lista_t.selection_set(idx)
            ep_sel()

    def ver_elenco(self):
        sel = self.arv.selection()
        if not sel or sel[0] not in self.por_iid:
            messagebox.showinfo('Elenco', 'Selecione uma serie (clique no cartao ou na linha).')
            return
        abrir_elenco(self, self.por_iid[sel[0]]['serie'])

    def ver_tmdb(self):
        sel = self.arv.selection()
        if not sel or sel[0] not in self.por_iid:
            messagebox.showinfo('TMDB', 'Selecione uma serie (clique no cartao ou na linha).')
            return
        abrir_no_tmdb(self, self.por_iid[sel[0]]['serie'])

    def conta_tmdb(self):
        sel = self.arv.selection()
        if not sel or sel[0] not in self.por_iid:
            messagebox.showinfo('TMDB', 'Selecione uma serie (clique no cartao ou na linha).')
            return
        dialogo_tmdb_conta(self, self.por_iid[sel[0]])

    def remover_serie(self):
        """Tira a serie selecionada do controle (tabela de grupos). Faz copia do banco antes; nao apaga videos nem historico."""
        sel = self.arv.selection()
        if not sel or sel[0] not in self.por_iid:
            messagebox.showinfo('Remover serie', 'Selecione uma serie (clique no cartao ou na linha).')
            return
        r = self.por_iid[sel[0]]
        nome, chave = r['serie'], r['chave']
        if not messagebox.askyesno('Remover serie', f'Remover "{nome}" do controle?\n\nOs videos e o historico de assistidos NAO sao apagados. '
                                                    'Uma copia do banco e guardada antes.\nSe a serie ainda tiver pasta em C:\\Series, ela pode '
                                                    'continuar aparecendo por causa da pasta.'):
            return
        db = self.db
        try:
            pasta_cfg = self.logica.dir_cfg(self.app.pasta)
            os.makedirs(os.path.join(pasta_cfg, 'backups'), exist_ok=True)
            pdb.copiar_banco(db, os.path.join(pasta_cfg, 'backups', f"padronizar_antes_de_remover_{datetime.now():%Y%m%d_%H%M%S}.db"))
            pdb.backup_tabela(db, 'grupos')
            pdb.excluir_linha(db, 'grupos', chave)
            for lista in ('series_streaming', 'series_ativas'):
                atual = self._ler_lista(lista)
                if chave in atual:
                    atual.discard(chave)
                    pdb.gravar_config(db, lista, '|'.join(sorted(atual)))
        except (OSError, ValueError) as e:
            self.var_msg.set(f'Nao removeu: {e}')
            return
        self.recarregar()
        try:
            self.app.aba_streaming.recarregar()
        except Exception:
            pass
        self.var_msg.set(f'"{nome}" removida do controle.  ' + self.var_msg.get())

    def todas_em_exibicao(self):
        """Passa a ignorar a situacao 'encerrada' do TMDB em todas as series que hoje aparecem como encerradas."""
        cal = pdb.ler_calendario(self.db)
        enc = {k for k, c in cal.items() if (c.get('situacao') or '').lower() in ext.ENCERRADA}
        if not enc:
            self.var_msg.set('Nenhuma serie aparece como encerrada.')
            return
        if not messagebox.askyesno('Em exibicao', f'{len(enc)} serie(s) aparecem como encerradas no TMDB. Tratar todas como em exibicao?'):
            return
        self._gravar_ativas(self._ler_ativas() | enc)
        self.recarregar()
        self.var_msg.set(f'{len(enc)} serie(s) agora tratadas como em exibicao.')

    # ---- dados
    def recarregar(self):
        L = self.logica
        try:
            eps = L.listar_biblioteca(self.app.pasta)
            series = L.todas_series(self.app.pasta, eps)
            db = self.db
            info, cal = pdb.ler_series_info(db), pdb.ler_calendario(db)
            stream = pdb.ler_streaming(db)
            ultimos = L.ler_ultimos_vistos(self.app.pasta, eps)
        except OSError as e:
            self.var_msg.set(f'Erro ao ler a pasta: {e}')
            return
        cfg = pdb.ler_dict(db, 'config')
        contagens = {}                                      # episodios por temporada (guardados ao atualizar o calendario)
        for k in series:
            try:
                contagens[k] = {int(a): int(b) for a, b in json.loads(cfg.get('temporadas_' + k) or '{}').items()}
            except ValueError:
                pass
        self.linhas = ext.montar_painel(series, eps, info, cal, ultimos, ativas=self._ler_ativas(), streaming=self._ler_lista('series_streaming'),
                                        contagens=contagens)
        self.stream = stream
        self._montar_abas_cat()
        self._exibir()
        novos = sum(1 for r in self.linhas if r['tag'] == 'novo')
        vazios = sum(1 for r in self.linhas if r['tag'] == 'vazio')
        cats = {c: sum(1 for r in self.linhas if r['categoria'] == c) for c in ext.CATEGORIAS}
        self.var_alertas.set('  |  '.join(f"{c.split(' /')[0]}: {n}" for c, n in cats.items()))
        self.app.definir_alertas(novos)
        self.var_msg.set(f'{len(self.linhas)} serie(s).  Calendario: ' + self._quando_calendario(cal) +
                         f'.  Atualizado as {datetime.now():%H:%M:%S}.')
        if not self._auto_feito:                 # uma vez por sessao, se o calendario estiver velho e houver chave
            self._auto_feito = True
            if ext.tmdb_chave(self.envs()) and ext.calendario_velho(cal, self._horas_calendario()):
                self.atualizar_calendario(auto=True)

    def _cat_atual(self):
        try:
            i = self.abas_cat.index(self.abas_cat.select())
        except tk.TclError:
            return None
        return ext.CATEGORIAS[i] if i < len(ext.CATEGORIAS) else None            # a ultima aba e "Todas"

    def _montar_abas_cat(self):
        nomes = ['Para assistir', 'Em dia', 'Encerradas', 'Pausadas']
        self._montando_cat = True
        try:
            for i, c in enumerate(ext.CATEGORIAS):
                self.abas_cat.tab(i, text=f"{nomes[i]} ({sum(1 for r in self.linhas if r['categoria'] == c)})")
            self.abas_cat.tab(len(ext.CATEGORIAS), text=f'Todas ({len(self.linhas)})')
            if not self._cat_inicial:                           # na 1a vez abre na primeira aba que tiver series
                self._cat_inicial = True
                alvo = next((i for i, c in enumerate(ext.CATEGORIAS) if any(r['categoria'] == c for r in self.linhas)), len(ext.CATEGORIAS))
                self.abas_cat.select(alvo)
        finally:
            self._montando_cat = False

    def _exibir(self, topo=False):
        """Mostra (tabela e cartoes) so as series da aba de categoria escolhida."""
        cat = self._cat_atual()
        stream = self.stream
        self.vis = [r for r in self.linhas if cat is None or r['categoria'] == cat]
        ativos_stream = set(self._ler_lista('series_streaming'))
        self.arv.delete(*self.arv.get_children())
        self.por_iid = {}
        for i, r in enumerate(self.vis):
            iid = f's{i}'
            self.por_iid[iid] = r
            v, p = r['visto'], r['proximo']
            falta = ', '.join(ext.se_txt(t, e) for t, e in r['faltando'][:4]) + (' ...' if len(r['faltando']) > 4 else '')
            self.arv.insert('', 'end', iid=iid, tags=tuple(t for t in (r['tag'], 'stream' if r['serie'].lower() in ativos_stream else '') if t), values=(
                r['serie'], r['categoria'].split(' /')[0], r['grupo'], r['status'], ext.se_txt(v['s'], v['e']) if v else '-',
                ext.se_txt(p['temporada'], p['episodio']) if p else '-', r['na_fila'], falta, r['lanca'],
                ext.provedores_curtos((stream.get(r['serie'].lower()) or {}).get('provedores') or ''), r['alerta']))
        self.ajustar()
        self.desenhar_cartoes()
        self.update_idletasks()                                 # o tamanho novo da grade precisa existir antes de rolar
        self.tela_cartoes.configure(scrollregion=self.tela_cartoes.bbox('all'))
        if topo or self.tela_cartoes.yview()[1] >= 1.0:         # troca de aba (ou nada a rolar): volta ao topo
            self.tela_cartoes.yview_moveto(0)

    # ---- cartoes (uma ficha por serie; a tabela continua disponivel em "Ver como: Tabela")
    LARG_CARTAO = 360

    def _montar_area_cartoes(self, quadro):
        self.area_cartoes = ttk.Frame(quadro)
        self.tela_cartoes = tk.Canvas(self.area_cartoes, highlightthickness=0)
        sb = ttk.Scrollbar(self.area_cartoes, orient='vertical', command=self.tela_cartoes.yview)
        self.tela_cartoes.configure(yscrollcommand=sb.set)
        self.tela_cartoes.pack(side='left', fill='both', expand=True)
        sb.pack(side='right', fill='y')
        self.grade = ttk.Frame(self.tela_cartoes)
        self._id_grade = self.tela_cartoes.create_window(0, 0, window=self.grade, anchor='nw')
        self.cartoes, self.colunas_cartoes, self._depois, self.cabecalhos = {}, 0, None, {}
        self.stream = {}
        self.tela_cartoes.bind('<Configure>', lambda e: self._agendar_layout())
        self.grade.bind('<Configure>', lambda e: self.tela_cartoes.configure(scrollregion=self.tela_cartoes.bbox('all')))
        self.tela_cartoes.bind('<Enter>', lambda e: self.tela_cartoes.bind_all('<MouseWheel>', self._roda))
        self.tela_cartoes.bind('<Leave>', lambda e: self.tela_cartoes.unbind_all('<MouseWheel>'))

    def _roda(self, e):
        self.tela_cartoes.yview_scroll(-1 if e.delta > 0 else 1, 'units')

    def trocar_modo(self):
        if self.var_modo.get() == 'cartoes':
            self.arv.quadro.pack_forget()
            self.area_cartoes.pack(fill='both', expand=True)
        else:
            self.area_cartoes.pack_forget()
            self.arv.quadro.pack(fill='both', expand=True)
            self.ajustar()

    def _agendar_layout(self):
        if self._depois:
            self.after_cancel(self._depois)
        self._depois = self.after(120, self._distribuir)

    def _distribuir(self):
        """Distribui os cartoes em tantas colunas quantas couberem na janela."""
        self._depois = None
        larg = max(self.tela_cartoes.winfo_width(), self.LARG_CARTAO)
        n = max(1, larg // (self.LARG_CARTAO + 10))
        self.tela_cartoes.itemconfigure(self._id_grade, width=larg)
        if n == self.colunas_cartoes and self.grade.grid_slaves():
            return
        self.colunas_cartoes = n
        for c in range(n):
            self.grade.columnconfigure(c, weight=1, uniform='cartao')
        linha_, col, atual = 0, 0, None
        for iid in self.cartoes:                      # uma faixa de titulo por categoria (Para assistir, Em dia, ...)
            cat = self.por_iid[iid]['categoria'] if self.cabecalhos else None
            if cat != atual and self.cabecalhos:
                if col:
                    linha_, col = linha_ + 1, 0
                self.cabecalhos[cat].grid(row=linha_, column=0, columnspan=n, sticky='ew', padx=5, pady=(12, 2))
                linha_, atual = linha_ + 1, cat
            self.cartoes[iid].grid(row=linha_, column=col, sticky='nsew', padx=5, pady=5)
            col += 1
            if col == n:
                linha_, col = linha_ + 1, 0

    def _poster_serie(self, serie):
        try:
            return self.app.biblioteca._poster(serie)
        except Exception:
            return None

    def desenhar_cartoes(self):
        for w in self.grade.winfo_children():
            w.destroy()
        self.cartoes, self.colunas_cartoes, self.cabecalhos = {}, 0, {}
        escolhido = self.var_nome.get()
        ativos_stream = set(self._ler_lista('series_streaming'))
        for cat in (ext.CATEGORIAS if self._cat_atual() is None else ()):       # faixas de titulo so na aba "Todas"
            qtd = sum(1 for r in self.vis if r['categoria'] == cat)
            if qtd:
                f = ttk.Frame(self.grade)
                ttk.Label(f, text=f'{cat}  ({qtd})', font=('Segoe UI', 12, 'bold')).pack(side='left')
                ttk.Separator(f, orient='horizontal').pack(side='left', fill='x', expand=True, padx=(10, 0))
                self.cabecalhos[cat] = f
        for i, r in enumerate(self.vis):
            iid = f's{i}'
            cor = {'novo': LARANJA, 'vazio': AZUL, 'inativa': CINZA}.get(r['tag'], None)
            negrito = r['tag'] == 'novo'
            eh_stream = r['serie'].lower() in ativos_stream
            bg = FUNDO_STREAM if eh_stream else 'white'
            quadro = tk.Frame(self.grade, highlightthickness=3 if eh_stream else 1, highlightbackground='#8a6d00' if eh_stream else '#cfd6e0', bd=0, background=bg, cursor='hand2')
            corpo = tk.Frame(quadro, background=bg)
            corpo.pack(fill='both', expand=True, padx=8, pady=6)
            img = self._poster_serie(r['serie'])
            if img is not None:
                tk.Label(corpo, image=img, background=bg).pack(side='left', anchor='n', padx=(0, 8))
            txt = tk.Frame(corpo, background=bg)
            txt.pack(side='left', fill='both', expand=True)
            larg = self.LARG_CARTAO - 40 - (img.width() + 8 if img is not None else 0)

            def linha(texto, fonte=('Segoe UI', 9), cor_=None, quadro_=txt, larg_=larg):
                if texto:
                    tk.Label(quadro_, text=texto, font=fonte, foreground=cor_ or '#222222', background=bg, wraplength=larg_,
                             justify='left', anchor='w').pack(anchor='w', fill='x')
            linha(('[STREAMING]  ' if eh_stream else '') + r['serie'], ('Segoe UI', 11, 'bold'), cor)
            linha(f"{r['grupo']}  ·  {r['status']}", cor_='#555555')
            v, p = r['visto'], r['proximo']
            linha('Ultimo visto: ' + (ext.se_txt(v['s'], v['e']) if v else '-') + '   ·   Proximo a ver: ' +
                  (ext.se_txt(p['temporada'], p['episodio']) if p else '-') + f"   ·   Na fila: {r['na_fila']}")
            if r['faltando']:
                linha('Faltando: ' + ', '.join(ext.se_txt(t, e) for t, e in r['faltando'][:6]) + (' ...' if len(r['faltando']) > 6 else ''))
            linha('Proximo lancamento: ' + r['lanca'] if r['lanca'] else '')
            onde = ext.provedores_curtos((self.stream.get(r['serie'].lower()) or {}).get('provedores') or '', 4)
            linha('Onde assistir: ' + onde if onde else '', cor_='#555555')
            linha(r['alerta'], ('Segoe UI', 9, 'bold') if negrito or r['tag'] == 'vazio' else ('Segoe UI', 9), cor)
            self.cartoes[iid] = quadro
            for w in [quadro, corpo, txt, *corpo.winfo_children(), *txt.winfo_children()]:
                w.bind('<Button-1>', lambda e, k=iid: self.clicar_cartao(k))
        self._distribuir()
        for iid, r in self.por_iid.items():
            if r['serie'] == escolhido:
                self._marcar_cartao(iid)

    def _marcar_cartao(self, iid):
        for k, q in self.cartoes.items():
            q.configure(highlightbackground=AZUL if k == iid else '#cfd6e0', highlightthickness=3 if k == iid else 1)

    def localizar(self, chave):
        """Seleciona a serie `chave` (busca global): no modo cartoes rola ate o cartao; na tabela, mostra a linha."""
        iid = next((i for i, x in self.por_iid.items() if x['chave'] == chave), None)
        if not iid:
            r = next((x for x in self.linhas if x['chave'] == chave), None)
            if r is not None:                                   # esta em outra aba de categoria: troca para ela
                self._montando_cat = True
                try:
                    self.abas_cat.select(ext.CATEGORIAS.index(r['categoria']))
                finally:
                    self._montando_cat = False
                self._exibir()
                iid = next((i for i, x in self.por_iid.items() if x['chave'] == chave), None)
        if not iid:
            self.var_msg.set('Serie nao aparece nesta aba.')
            return False
        self.clicar_cartao(iid)
        try:
            card = self.cartoes.get(iid)
            if card is not None and self.var_modo.get() == 'cartoes':
                self.update_idletasks()
                total = max(1, self.grade.winfo_height())
                self.tela_cartoes.yview_moveto(max(0, card.winfo_y() - 6) / total)
        except tk.TclError:
            pass
        return True

    def clicar_cartao(self, iid):
        self.arv.selection_set(iid)
        self.arv.see(iid)
        self.selecionar()
        self._marcar_cartao(iid)

    def _horas_calendario(self):
        try:
            return max(1, int(self.logica.ler_config(self.app.pasta, 'config').get('calendario_horas', 12)))
        except ValueError:
            return 12

    @staticmethod
    def _quando_calendario(cal):
        datas = [r['atualizado_em'] for r in cal.values() if r.get('atualizado_em')]
        if not datas:
            return 'ainda nao consultado'
        try:
            return 'consultado em ' + datetime.strptime(min(datas), '%Y-%m-%dT%H:%M:%S').strftime('%d/%m %H:%M')
        except ValueError:
            return 'consultado'

    def ajustar(self):
        """Colunas ajustadas a janela (caixa marcada) ou nos tamanhos originais (use a barra de rolagem)."""
        if self.var_ajusta.get():
            ajustar_colunas(self.arv)
        else:
            for c, w in self.arv.larguras_base.items():
                self.arv.column(c, width=w, stretch=False)

    # ---- status / observacao (a nota foi retirada da tela; o valor que ja estava gravado e mantido)
    def selecionar(self, _e=None):
        sel = self.arv.selection()
        if not sel or sel[0] not in self.por_iid:
            return
        r = self.por_iid[sel[0]]
        self.var_nome.set(r['serie'])
        self.var_status.set(r['status'])
        self.var_obs.set(r['obs'])
        self.var_ativa.set(r['chave'] in self._ler_ativas())
        self.var_stream_aba.set(r['chave'] in self._ler_lista('series_streaming'))

    def salvar(self):
        nome = self.var_nome.get()
        if not nome:
            self.var_msg.set('Selecione uma serie na lista.')
            return
        try:
            nota_antiga = next((r['nota'] for r in self.linhas if r['serie'] == nome), None)
            pdb.salvar_series_info(self.db, nome, self.var_status.get(), nota_antiga, self.var_obs.get())
            ativas = self._ler_ativas()
            (ativas.add if self.var_ativa.get() else ativas.discard)(nome.lower())
            self._gravar_ativas(ativas)
            fl = self._ler_lista('series_streaming')
            (fl.add if self.var_stream_aba.get() else fl.discard)(nome.lower())
            pdb.gravar_config(self.db, 'series_streaming', '|'.join(sorted(fl)))
        except (ValueError, tk.TclError) as e:
            self.var_msg.set(f'Nao salvou: {e}')
            return
        self.recarregar()
        self.var_msg.set(f'{nome}: status "{self.var_status.get()}" salvo.')

    # ---- calendario (thread -> fila -> tela)
    def atualizar_calendario(self, auto=False):
        if self.ocupado:
            return
        chave = ext.tmdb_chave(self.envs())
        if not chave:
            self.var_msg.set('Para o calendario, coloque TMDB_API_KEY no .env (chave gratis em themoviedb.org > Configuracoes > API).')
            return
        nomes = [r['serie'] for r in self.linhas if r['status'] == 'acompanhando']
        if not nomes:
            self.var_msg.set('Nenhuma serie acompanhada para consultar.')
            return
        db = self.db
        estado = pdb.ler_estado(db)
        self.ocupado = True
        self.btn_cal.configure(state='disabled')
        pais, com_stream = ext.tmdb_pais(self.envs()), av._sim(pdb.ler_dict(db, 'config').get('streaming'), True)
        threading.Thread(target=self._trabalho_calendario, args=(db, nomes, chave, estado, pais, com_stream), daemon=True).start()
        self.after(200, self._drenar)

    def mudar_grupo(self):
        """Janela para mover series ja cadastradas de grupo (ex.: de "Eu" para "Eu e Esposa"). Selecione varias com Ctrl/Shift."""
        try:
            db = self.db
            with pdb.conexao(db) as c:
                linhas = c.execute('SELECT serie, valor FROM grupos WHERE ativo=1 ORDER BY serie COLLATE NOCASE').fetchall()
            grupos = sorted({v for _, v in linhas if v} | {
                n for n in os.listdir(self.app.pasta) if os.path.isdir(os.path.join(self.app.pasta, n)) and not n.startswith('_')})
        except (OSError, ValueError) as e:
            messagebox.showerror('Mudar grupo', f'Nao consegui ler as series: {e}')
            return
        win = tk.Toplevel(self)
        win.title('Mudar grupo')
        _posicionar(win, 460, 560)
        win.transient(self.winfo_toplevel())
        try:
            ico = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'icone.ico')
            if os.path.exists(ico):
                win.iconbitmap(ico)
        except tk.TclError:
            pass
        ttk.Label(win, text='Selecione as series (Ctrl/Shift para varias) e escolha o novo grupo.', padding=8).pack(anchor='w')
        quadro = ttk.Frame(win, padding=(8, 0))
        quadro.pack(fill='both', expand=True)
        lista = tk.Listbox(quadro, selectmode='extended', font=('Segoe UI', 10), exportselection=False)
        sb = ttk.Scrollbar(quadro, orient='vertical', command=lista.yview)
        lista.configure(yscrollcommand=sb.set)
        lista.pack(side='left', fill='both', expand=True)
        sb.pack(side='right', fill='y')
        nomes = []
        for nome, g in linhas:
            nomes.append(nome)
            lista.insert('end', f'{nome}  [{g or "-"}]')
        linha = ttk.Frame(win, padding=8)
        linha.pack(fill='x')
        ttk.Label(linha, text='Novo grupo:').pack(side='left')
        var_g = tk.StringVar(value='Eu e Esposa' if 'Eu e Esposa' in grupos else grupos[0])
        ttk.Combobox(linha, textvariable=var_g, values=grupos, state='readonly', width=18).pack(side='left', padx=6)
        var_r = tk.StringVar()
        ttk.Label(win, textvariable=var_r, padding=(8, 0), wraplength=430).pack(anchor='w')

        def aplicar():
            escolhidas = [nomes[i] for i in lista.curselection()]
            if not escolhidas:
                var_r.set('Selecione ao menos uma serie.')
                return
            grupo = var_g.get()
            try:
                pasta_cfg = self.logica.dir_cfg(self.app.pasta)
                os.makedirs(os.path.join(pasta_cfg, 'backups'), exist_ok=True)
                pdb.copiar_banco(db, os.path.join(pasta_cfg, 'backups', f"padronizar_antes_de_mudar_grupo_{datetime.now():%Y%m%d_%H%M%S}.db"))
                with pdb.conexao(db) as c:
                    c.executemany('UPDATE grupos SET valor=? WHERE serie=?', [(grupo, n) for n in escolhidas])
            except (OSError, ValueError) as e:
                var_r.set(f'Nao gravou: {e}')
                return
            self.recarregar()
            for i in lista.curselection():
                lista.delete(i)
                lista.insert(i, f'{nomes[i]}  [{grupo}]')
            lista.selection_clear(0, 'end')
            var_r.set(f'{len(escolhidas)} serie(s) movida(s) para "{grupo}".')

        ttk.Button(linha, text='Mudar grupo', command=aplicar).pack(side='left', padx=(10, 0))
        ttk.Button(linha, text='Fechar', command=win.destroy).pack(side='left', padx=6)

    def adicionar_series(self):
        """Janela para incluir varias series de uma vez (uma por linha). Se existir `importar_series.txt` na pasta de configuracao
        (_Organizador), a lista ja vem preenchida. Linhas com # sao ignoradas. Faz copia do banco antes de gravar."""
        L = self.logica
        pasta_cfg = L.dir_cfg(self.app.pasta)
        arq = os.path.join(pasta_cfg, 'importar_series.txt')
        try:
            db = self.db
            grupos = sorted({v for v in pdb.ler_dict(db, 'grupos').values() if v} | {
                n for n in os.listdir(self.app.pasta) if os.path.isdir(os.path.join(self.app.pasta, n)) and not n.startswith('_')})
        except OSError:
            grupos = []
        if not grupos:
            grupos = ['Eu']
        win = tk.Toplevel(self)
        win.title('Adicionar series')
        _posicionar(win, 560, 600)
        win.transient(self.winfo_toplevel())
        try:
            ico = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'icone.ico')
            if os.path.exists(ico):
                win.iconbitmap(ico)
        except tk.TclError:
            pass
        ttk.Label(win, text='Uma serie por linha (linhas com # sao ignoradas). Nao use ":" no nome.', padding=8).pack(anchor='w')
        quadro = ttk.Frame(win, padding=(8, 0))
        quadro.pack(fill='both', expand=True)
        caixa = tk.Text(quadro, wrap='none', undo=True, font=('Segoe UI', 10))
        sb = ttk.Scrollbar(quadro, orient='vertical', command=caixa.yview)
        caixa.configure(yscrollcommand=sb.set)
        caixa.pack(side='left', fill='both', expand=True)
        sb.pack(side='right', fill='y')
        if os.path.exists(arq):
            try:
                with open(arq, encoding='utf-8-sig') as f:
                    caixa.insert('1.0', f.read())
            except OSError:
                pass
        linha = ttk.Frame(win, padding=8)
        linha.pack(fill='x')
        ttk.Label(linha, text='Grupo (pasta):').pack(side='left')
        var_g = tk.StringVar(value='Eu' if 'Eu' in grupos else grupos[0])
        ttk.Combobox(linha, textvariable=var_g, values=grupos, state='readonly', width=18).pack(side='left', padx=6)
        var_stream_add = tk.BooleanVar(value=False)
        ttk.Checkbutton(win, text='Sao series de streaming (aparecem na aba Streaming; sem arquivos)', variable=var_stream_add).pack(anchor='w', padx=8)
        var_visto = tk.BooleanVar(value=True)
        ttk.Checkbutton(win, text='Ja assisti tudo ate o ultimo episodio lancado (grava so em "Ultimos vistos";\n'
                                  'NAO entra no historico de assistidos nem nas estatisticas do mes)', variable=var_visto).pack(anchor='w', padx=8)
        var_r = tk.StringVar()
        ttk.Label(win, textvariable=var_r, padding=(8, 4), wraplength=520).pack(anchor='w')

        def abrir():
            nome = filedialog.askopenfilename(parent=win, title='Abrir lista', filetypes=[('Texto', '*.txt'), ('Todos', '*.*')])
            if nome:
                try:
                    with open(nome, encoding='utf-8-sig') as f:
                        caixa.delete('1.0', 'end')
                        caixa.insert('1.0', f.read())
                except OSError as e:
                    var_r.set(f'Nao abriu: {e}')

        def adicionar():
            nomes = []
            for t in caixa.get('1.0', 'end').splitlines():
                t = t.strip()
                if t and not t.startswith('#') and t.lower() not in [n.lower() for n in nomes]:
                    nomes.append(t)
            if not nomes:
                var_r.set('Nenhuma serie na lista.')
                return
            ruins = [n for n in nomes if any(c in n for c in '\\/:*?"<>|')]
            if ruins:
                var_r.set('Nome com caractere invalido (\\ / : * ? " < > |): ' + ', '.join(ruins[:5]))
                return
            grupo = var_g.get()
            try:
                db = self.db
                existentes = pdb.chaves_conhecidas(db, 'grupos')
                conhecidas = {ext.chave_serie(c) for c in existentes}
                novas = [n for n in nomes if n.lower() not in existentes and ext.chave_serie(n) not in conhecidas]
                if not novas:
                    var_r.set('Todas ja estao no controle.')
                    return
                os.makedirs(os.path.join(pasta_cfg, 'backups'), exist_ok=True)
                pdb.copiar_banco(db, os.path.join(pasta_cfg, 'backups', f"padronizar_antes_de_adicionar_{datetime.now():%Y%m%d_%H%M%S}.db"))
                with pdb.conexao(db) as c:
                    c.executemany('INSERT OR IGNORE INTO grupos (chave, serie, valor, ativo) VALUES (?, ?, ?, 1)',
                                  [(n.lower(), n, grupo) for n in novas])
            except (OSError, ValueError) as e:
                var_r.set(f'Nao gravou: {e}')
                return
            if var_stream_add.get():
                try:
                    fl = self._ler_lista('series_streaming') | {n.lower() for n in novas}
                    pdb.gravar_config(db, 'series_streaming', '|'.join(sorted(fl)))
                except (OSError, ValueError):
                    pass
            self.recarregar()
            texto = f'{len(novas)} serie(s) adicionada(s) ao grupo "{grupo}" (ja estavam: {len(nomes) - len(novas)}). '
            chave = ext.tmdb_chave(self.envs())
            if var_visto.get() and chave:
                texto += 'Consultando o TMDB para marcar o ultimo episodio visto de cada uma...'
                self._marcar_ja_vistas(novas, chave, var_r)
            elif var_visto.get():
                texto += 'Sem TMDB_API_KEY no .env: nao deu para marcar o ultimo visto (use Manutencao > Ultimos vistos).'
            else:
                texto += 'Use "Atualizar calendario (TMDB)" para trazer lancamentos e onde assistir.'
            self.var_msg.set(texto)
            var_r.set(texto)
            caixa.delete('1.0', 'end')

        def em_exibicao():
            alt = os.path.join(pasta_cfg, 'importar_em_exibicao.txt')
            try:
                with open(alt, encoding='utf-8-sig') as f:
                    caixa.delete('1.0', 'end')
                    caixa.insert('1.0', f.read())
                var_visto.set(False)
                var_r.set('Lista "em exibicao" carregada; a caixa "Ja assisti tudo" foi desmarcada.')
            except OSError:
                var_r.set('Nao achei importar_em_exibicao.txt na pasta _Organizador.')

        ttk.Button(linha, text='Carregar "em exibicao"', command=em_exibicao).pack(side='left', padx=(10, 0))
        ttk.Button(linha, text='Abrir .txt...', command=abrir).pack(side='left', padx=(6, 0))
        ttk.Button(linha, text='Adicionar', command=adicionar).pack(side='left', padx=6)
        ttk.Button(linha, text='Fechar', command=win.destroy).pack(side='left')

    def adicionar_por_id(self):
        """Inclui uma serie pelo codigo (ou link) do TMDB: o codigo fica gravado e o calendario/streaming/poster dela sao buscados."""
        chave = ext.tmdb_chave(self.envs())
        if not chave:
            messagebox.showinfo('Adicionar por ID', 'Defina TMDB_API_KEY no .env para consultar o TMDB.')
            return
        L = self.logica
        pasta_cfg = L.dir_cfg(self.app.pasta)
        try:
            db = self.db
            grupos = sorted({v for v in pdb.ler_dict(db, 'grupos').values() if v} | {
                n for n in os.listdir(self.app.pasta) if os.path.isdir(os.path.join(self.app.pasta, n)) and not n.startswith('_')})
        except OSError:
            grupos = []
        grupos = grupos or ['Eu']
        win = tk.Toplevel(self)
        win.title('Adicionar serie pelo ID do TMDB')
        win.transient(self.winfo_toplevel())
        _posicionar(win, 560, 420)
        try:
            ico = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'icone.ico')
            if os.path.exists(ico):
                win.iconbitmap(ico)
        except tk.TclError:
            pass
        ttk.Label(win, text='Cole o ID ou o link da serie no TMDB (ex.: 272418 ou themoviedb.org/tv/272418-robin-hood).',
                  padding=(10, 10, 10, 4), wraplength=520).pack(anchor='w')
        l1 = ttk.Frame(win, padding=(10, 2))
        l1.pack(fill='x')
        var_id = tk.StringVar()
        ent = ttk.Entry(l1, textvariable=var_id, width=46)
        ent.pack(side='left')
        var_info = tk.StringVar()
        ttk.Label(win, textvariable=var_info, padding=(10, 6), wraplength=520, justify='left').pack(anchor='w')
        l2 = ttk.Frame(win, padding=(10, 2))
        l2.pack(fill='x')
        ttk.Label(l2, text='Nome no controle:').pack(side='left')
        var_nome = tk.StringVar()
        ttk.Entry(l2, textvariable=var_nome, width=40).pack(side='left', padx=6)
        l3 = ttk.Frame(win, padding=(10, 4))
        l3.pack(fill='x')
        ttk.Label(l3, text='Grupo:').pack(side='left')
        var_g = tk.StringVar(value='Eu' if 'Eu' in grupos else grupos[0])
        ttk.Combobox(l3, textvariable=var_g, values=grupos, state='readonly', width=18).pack(side='left', padx=6)
        var_stream = tk.BooleanVar(value=False)
        ttk.Checkbutton(win, text='Vejo por streaming (aparece na aba Streaming; sem arquivos)', variable=var_stream).pack(anchor='w', padx=10)
        var_visto = tk.BooleanVar(value=False)
        ttk.Checkbutton(win, text='Ja assisti tudo ate o ultimo episodio lancado (nao entra nas estatisticas do mes)',
                        variable=var_visto).pack(anchor='w', padx=10)
        var_r = tk.StringVar()
        ttk.Label(win, textvariable=var_r, padding=10, wraplength=520, justify='left').pack(anchor='w')
        dados = {}

        def buscar():
            tid = ext.tmdb_id_de_texto(var_id.get())
            if not tid:
                var_r.set('Nao entendi o ID. Use so o numero ou o link da pagina da serie (.../tv/272418-...).')
                return
            win.config(cursor='watch')
            win.update_idletasks()
            try:
                f = ext.tmdb_ficha_serie(tid, chave)
            except Exception as e:
                var_r.set(f'Nao achei no TMDB: {e}')
                dados.clear()
                return
            finally:
                win.config(cursor='')
            nome = re.sub(r'\s*[:/\\*?"<>|]+\s*', ' ', f['nome']).strip()
            with pdb.conexao(self.db) as c:
                conhecidas = {ext.chave_serie(r['serie']) for r in c.execute('SELECT serie FROM grupos')}
            if ext.chave_serie(nome) in conhecidas and f['ano']:
                nome = f"{nome} ({f['ano']})"                  # ja existe uma com esse nome: o ano diferencia
            dados.update({'tid': tid, 'f': f})
            var_nome.set(nome)
            var_info.set(f"{f['nome']}" + (f" ({f['ano']})" if f['ano'] else '') + f"  -  {f['situacao'] or 'sem status'}  -  "
                         f"{f['temporadas']} temporada(s), {f['episodios']} episodio(s).")
            var_r.set('Confira o nome e clique em Adicionar.')

        def adicionar():
            if not dados:
                buscar()
                if not dados:
                    return
            nome = var_nome.get().strip()
            if not nome or any(c in nome for c in '\\/:*?"<>|'):
                var_r.set('Nome vazio ou com caractere invalido (\\ / : * ? " < > |).')
                return
            try:
                db = self.db
                existentes = pdb.chaves_conhecidas(db, 'grupos')
                if nome.lower() in existentes:                  # o ano no nome ('Robin Hood (2025)') separa series de mesmo nome
                    var_r.set('Ja existe uma serie com esse nome no controle. Mude o nome (ex.: acrescente o ano).')
                    return
                os.makedirs(os.path.join(pasta_cfg, 'backups'), exist_ok=True)
                pdb.copiar_banco(db, os.path.join(pasta_cfg, 'backups', f"padronizar_antes_de_adicionar_{datetime.now():%Y%m%d_%H%M%S}.db"))
                with pdb.conexao(db) as c:
                    c.execute('INSERT OR IGNORE INTO grupos (chave, serie, valor, ativo) VALUES (?, ?, ?, 1)', (nome.lower(), nome, var_g.get()))
                est = pdb.ler_estado(db).get(nome.lower()) or {}
                est['tmdb'] = dados['tid']
                pdb.gravar_estado(db, {nome.lower(): est})
                if var_stream.get():
                    fl = self._ler_lista('series_streaming') | {nome.lower()}
                    pdb.gravar_config(db, 'series_streaming', '|'.join(sorted(fl)))
            except (OSError, ValueError) as e:
                var_r.set(f'Nao gravou: {e}')
                return
            self.recarregar()
            try:
                self.app.aba_streaming.recarregar()
            except Exception:
                pass
            var_r.set(f'"{nome}" adicionada ao grupo "{var_g.get()}" (TMDB {dados["tid"]}). Buscando calendario e onde assistir...')
            self.var_msg.set(var_r.get())
            self._atualizar_uma(nome, chave, var_r, marcar_visto=var_visto.get())
            dados.clear()

        ttk.Button(l1, text='Buscar', command=buscar).pack(side='left', padx=6)
        ent.bind('<Return>', lambda e: buscar())
        b = ttk.Frame(win, padding=10)
        b.pack(fill='x')
        ttk.Button(b, text='Adicionar', command=adicionar).pack(side='left')
        ttk.Button(b, text='Fechar', command=win.destroy).pack(side='left', padx=6)
        ent.focus_set()

    def _atualizar_uma(self, nome, chave, var_r, marcar_visto=False):
        """Em segundo plano: calendario + onde assistir + poster de uma serie; opcionalmente define o ultimo visto = ultimo lancado."""
        db = self.db
        estado = pdb.ler_estado(db)
        fila = queue.Queue()

        def trabalho():
            try:
                _ok, erros, novos = ext.atualizar_calendario(db, [nome], chave, estado)
                if novos:
                    pdb.gravar_estado(db, novos)
                cal = pdb.ler_calendario(db)
                try:
                    ext.atualizar_streaming(db, [nome], chave, estado, cal)
                except ext.ErroExterno:
                    pass
                try:
                    ext.atualizar_posters_tmdb([nome], chave, pdb.ler_estado(db), cal, self.app.biblioteca._pasta_posters(), self.app.biblioteca.POSTER_L)
                except Exception:
                    pass
                msg = f'"{nome}": calendario atualizado.'
                r = cal.get(nome.lower())
                if erros:
                    msg = f'"{nome}": ' + '; '.join(t for _n, t in erros)
                elif marcar_visto and r and r.get('ult_t') and r.get('ult_e'):
                    pdb.backup_tabela(db, 'ultimos_vistos')
                    pdb.salvar_linha(db, 'ultimos_vistos', nome, f"S{int(r['ult_t']):02d}E{int(r['ult_e']):02d}", 1, None)
                    msg += f" Ultimo visto definido em S{int(r['ult_t']):02d}E{int(r['ult_e']):02d}."
                fila.put(msg)
            except Exception as e:
                fila.put(f'Nao consegui consultar o TMDB: {e}')

        threading.Thread(target=trabalho, daemon=True).start()

        def espera():
            try:
                t = fila.get_nowait()
            except queue.Empty:
                self.after(400, espera)
                return
            try:
                self.app.biblioteca.carregar_jf()
            except Exception:
                pass
            self.recarregar()
            try:
                self.app.aba_streaming.recarregar()
            except Exception:
                pass
            self.var_msg.set(t)
            try:
                var_r.set(t)
            except tk.TclError:
                pass
        self.after(400, espera)

    def _marcar_ja_vistas(self, nomes, chave, var_r):
        """Em segundo plano: consulta o TMDB, grava o calendario e define "Ultimos vistos" = ultimo episodio ja lancado.
        So mexe na tabela ultimos_vistos (nada vai para assistidas, entao as estatisticas do mes nao mudam)."""
        db = self.db
        estado = pdb.ler_estado(db)
        fila = queue.Queue()

        def trabalho():
            try:
                _ok, erros, novos = ext.atualizar_calendario(db, nomes, chave, estado)
                if novos:
                    pdb.gravar_estado(db, novos)
                cal = pdb.ler_calendario(db)
                marcadas, sem = 0, [n for n, _t in erros]
                pdb.backup_tabela(db, 'ultimos_vistos')
                for n in nomes:
                    r = cal.get(n.lower())
                    if r and r.get('ult_t') and r.get('ult_e'):
                        pdb.salvar_linha(db, 'ultimos_vistos', n, f"S{int(r['ult_t']):02d}E{int(r['ult_e']):02d}", 1, None)
                        marcadas += 1
                    elif n not in sem:
                        sem.append(n)
                fila.put(f'Ultimo visto definido em {marcadas} serie(s).' +
                         (f' Sem dados no TMDB ({len(sem)}): ' + ', '.join(sem[:12]) + ('...' if len(sem) > 12 else '') if sem else ''))
            except Exception as e:
                fila.put(f'Nao consegui consultar o TMDB: {e}')

        threading.Thread(target=trabalho, daemon=True).start()

        def espera():
            try:
                t = fila.get_nowait()
            except queue.Empty:
                self.after(400, espera)
                return
            self.recarregar()
            self.var_msg.set(t)
            try:
                var_r.set(t)
            except tk.TclError:
                pass
        self.after(400, espera)

    def exportar_ics(self):
        """Grava um .ics com as estreias conhecidas (importe no Google Agenda: Configuracoes > Importar)."""
        try:
            _db, _eps, linhas = av.levantar(self.logica, self.app.pasta)
        except OSError as e:
            self.var_msg.set(f'Erro ao ler a pasta: {e}')
            return
        n = sum(1 for r in linhas if r['tipo'] == ext.TIPO_FUTURO and r.get('data'))
        if not n:
            self.var_msg.set('Nenhuma estreia conhecida: atualize o calendario (TMDB) primeiro.')
            return
        pasta = ext.pega_env(self.envs(), 'BACKUP_PASTA')
        destino = filedialog.asksaveasfilename(parent=self, title='Salvar calendario de estreias', defaultextension='.ics',
                                               initialfile='estreias.ics', initialdir=pasta if pasta and os.path.isdir(pasta) else None,
                                               filetypes=[('Calendario (.ics)', '*.ics')])
        if not destino:
            return
        try:
            with open(destino, 'w', encoding='utf-8', newline='') as f:
                f.write(av.gerar_ics(linhas))
        except OSError as e:
            messagebox.showerror('Salvar', str(e), parent=self)
            return
        self.var_msg.set(f'{n} estreia(s) gravada(s) em {destino}. No Google Agenda: Configuracoes > Importar e exportar > Importar.')

    def _trabalho_calendario(self, db, nomes, chave, estado, pais='BR', com_stream=True):
        try:
            ok, erros, novos = ext.atualizar_calendario(
                db, nomes, chave, estado, progresso=lambda n, t, nome: self.fila.put(('prog', n, t, nome)))
            if com_stream:
                try:
                    ext.atualizar_streaming(db, nomes, chave, estado, pdb.ler_calendario(db), pais)
                except ext.ErroExterno:
                    pass
            if novos:
                pdb.gravar_estado(db, novos)
            self.fila.put(('fim', ok, erros))
        except Exception as e:
            self.fila.put(('fim', 0, [('', str(e))]))

    def _drenar(self):
        fim = None
        try:
            while True:
                m = self.fila.get_nowait()
                if m[0] == 'prog':
                    self.var_msg.set(f'Calendario {m[1]}/{m[2]}: {m[3]}')
                elif m[0] == 'fim':
                    fim = m
        except queue.Empty:
            pass
        if fim is None:
            self.after(200, self._drenar)
            return
        self.ocupado = False
        self.btn_cal.configure(state='normal')
        self.recarregar()
        _, ok, erros = fim
        msg = f'Calendario atualizado: {ok} serie(s).'
        if erros:
            msg += '  Sem dados: ' + '; '.join(f'{n} ({t})' if n else t for n, t in erros[:6]) + ('...' if len(erros) > 6 else '')
        self.var_msg.set(msg)


# ====================================================================== aba Estatisticas
class AbaEstatisticas(_Base):
    def __init__(self, master, app, logica):
        super().__init__(master, app, logica)
        self.meses = []
        barra = ttk.Frame(self, padding=(10, 10, 10, 4))
        barra.pack(fill='x')
        ttk.Button(barra, text='Atualizar', command=self.recarregar).pack(side='left')
        self.var_resumo = tk.StringVar()
        ttk.Label(self, textvariable=self.var_resumo, font=('Segoe UI', 10, 'bold'), padding=(10, 2), wraplength=950).pack(fill='x')

        ttk.Label(self, text='Episodios assistidos por mes', padding=(10, 6, 10, 0)).pack(anchor='w')
        self.canvas = tk.Canvas(self, height=170, highlightthickness=0)
        self.canvas.pack(fill='x', padx=10)
        self.canvas.bind('<Configure>', lambda e: self.desenhar())

        corpo = ttk.PanedWindow(self, orient='horizontal')
        corpo.pack(fill='both', expand=True, padx=10, pady=6)
        e1 = ttk.LabelFrame(corpo, text='Series mais assistidas', padding=4)
        self.t_series = _tabela(e1, [('serie', 'Serie', 230), ('n', 'Episodios', 80)], 8)
        self.t_series.quadro.pack(fill='both', expand=True)
        corpo.add(e1, weight=1)
        e2 = ttk.LabelFrame(corpo, text='Espaco em disco (episodios na pasta)', padding=4)
        self.t_disco = _tabela(e2, [('serie', 'Serie', 200), ('n', 'Episodios', 70), ('tam', 'Tamanho', 90)], 8)
        self.t_disco.quadro.pack(fill='both', expand=True)
        self.var_disco = tk.StringVar()
        ttk.Label(e2, textvariable=self.var_disco, wraplength=420, justify='left').pack(anchor='w', pady=(4, 0))
        corpo.add(e2, weight=1)
        e3 = ttk.LabelFrame(corpo, text='Series por canal (duplo clique na serie para ir ate ela)', padding=4)
        self.t_canais = ttk.Treeview(e3, columns=('info',), show='tree headings', height=8, selectmode='browse')
        self.t_canais.heading('#0', text='Canal / serie')
        self.t_canais.heading('info', text='Grupo / ultimo visto')
        self.t_canais.column('#0', width=230)
        self.t_canais.column('info', width=150)
        sbc = ttk.Scrollbar(e3, orient='vertical', command=self.t_canais.yview)
        self.t_canais.configure(yscrollcommand=sbc.set)
        sbc.pack(side='right', fill='y')
        self.t_canais.pack(side='left', fill='both', expand=True)
        self.t_canais.bind('<Double-1>', self.ir_para_serie)
        self.t_canais.bind('<Return>', self.ir_para_serie)
        self.t_canais.tag_configure('canal', font=NEGRITO)
        self._canal_serie = {}
        corpo.add(e3, weight=1)
        self.rodape()

    def _canais(self):
        db = self.db
        with pdb.conexao(db) as c:
            grupos = {r['chave']: (r['serie'], r['valor']) for r in c.execute('SELECT chave, serie, valor FROM grupos WHERE ativo = 1')}
        info = pdb.ler_series_info(db)
        grupos = {k: v for k, v in grupos.items() if (info.get(k) or {}).get('status', 'acompanhando') == 'acompanhando'}
        aberto = {self.t_canais.item(i, 'text').rsplit(' (', 1)[0] for i in self.t_canais.get_children() if self.t_canais.item(i, 'open')}
        self.t_canais.delete(*self.t_canais.get_children())
        self._canal_serie = {}
        for n, (canal, lista) in enumerate(ext.series_por_canal(grupos, pdb.ler_streaming(db), self._ler_lista('series_streaming'),
                                                                pdb.ler_dict(db, 'ultimos_vistos'))):
            pid = self.t_canais.insert('', 'end', iid=f'c{n}', text=f'{canal} ({len(lista)})', open=canal in aberto, tags=('canal',))
            for j, s in enumerate(lista):
                iid = f'c{n}s{j}'
                self._canal_serie[iid] = s['chave']
                self.t_canais.insert(pid, 'end', iid=iid, text=s['serie'], values=(f"{s['grupo']}  |  {s['visto']}" + ('  |  streaming' if s['streaming'] else ''),))

    def ir_para_serie(self, _e=None):
        sel = self.t_canais.selection()
        if not sel:
            return
        chave = self._canal_serie.get(sel[0])
        if not chave:                                         # linha do canal: abre/fecha
            self.t_canais.item(sel[0], open=not self.t_canais.item(sel[0], 'open'))
            return
        aba = self.app.aba_series
        self.app.abas.select(aba)
        aba.recarregar()
        aba.localizar(chave)

    def recarregar(self):
        db = self.db
        st = ext.estatisticas(pdb.episodios_assistidos(db))
        self.meses = st['por_mes']
        ult = ext.data_br(st['ultima'])
        self.var_resumo.set(f"Assistidos no total: {st['total']}   |   neste mes: {st['mes_atual']}   |   ultimos 30 dias: {st['ultimos_30']}"
                            + (f'   |   ultimo em {ult}' if ult else ''))
        self.desenhar()
        try:
            self._canais()
        except Exception as e:
            self.var_msg.set(f'Series por canal: {e}')
        self.t_series.delete(*self.t_series.get_children())
        for i, (serie, n) in enumerate(st['series'].most_common(60)):
            self.t_series.insert('', 'end', iid=f'a{i}', values=(serie, n))
        try:
            eps = self.logica.listar_biblioteca(self.app.pasta)
            por, total, (dtotal, dusado, dlivre) = ext.uso_disco(self.app.pasta, eps)
            vistos = ext.ja_vistos_no_disco(eps, self.logica.ler_ultimos_vistos(self.app.pasta, eps))
        except OSError as e:
            self.var_msg.set(f'Erro ao ler a pasta: {e}')
            return
        self.t_disco.delete(*self.t_disco.get_children())
        for i, (serie, (n, b)) in enumerate(sorted(por.items(), key=lambda kv: -kv[1][1])):
            self.t_disco.insert('', 'end', iid=f'd{i}', values=(serie, n, ext.tamanho_humano(b)))
        txt = f'Biblioteca: {len(eps)} episodio(s), {ext.tamanho_humano(total)}.'
        if dtotal:
            txt += f'  Disco: {ext.tamanho_humano(dlivre)} livres de {ext.tamanho_humano(dtotal)} ({dusado * 100 // dtotal}% usado).'
        if vistos:
            txt += (f'  Ja vistos ainda no disco: {len(vistos)} episodio(s), {ext.tamanho_humano(sum(v["tamanho"] for v in vistos))} '
                    '(aba Qualidade > Verificar para limpar).')
        self.var_disco.set(txt)
        self.var_msg.set(f'Atualizado as {datetime.now():%H:%M:%S}.')

    def desenhar(self):
        c = self.canvas
        c.delete('all')
        if not self.meses:
            return
        larg, alt = max(c.winfo_width(), 400), 170
        base, topo = alt - 24, 22
        maior = max(n for _m, n in self.meses) or 1
        passo = (larg - 20) / len(self.meses)
        c.create_line(10, base, larg - 10, base, fill=CINZA)
        for i, (mes, n) in enumerate(self.meses):
            x0 = 10 + i * passo + passo * 0.18
            x1 = 10 + (i + 1) * passo - passo * 0.18
            h = (base - topo) * n / maior
            if n:
                c.create_rectangle(x0, base - h, x1, base, fill=AZUL, outline=AZUL)
            c.create_text((x0 + x1) / 2, base - h - 8, text=str(n), font=('Segoe UI', 8))
            c.create_text((x0 + x1) / 2, base + 11, text=f'{mes[5:]}/{mes[2:4]}', font=('Segoe UI', 8))
        try:
            import tema_pj                                # textos do grafico seguem o tema
            tema_pj.pintar_canvas(c)
            c._desenhar = self.desenhar                   # redesenha ao trocar o tema
        except Exception:
            pass


def _tam_arquivo(caminho):
    try:
        return os.path.getsize(caminho)
    except OSError:
        return 0


# ====================================================================== aba Qualidade
class AbaStreaming(_Base):
    """'Para assistir' das series vistas por streaming (sem arquivo), no mesmo formato da aba Para assistir: abas por grupo e um
    cartao por serie com o proximo episodio, se ja foi lancado e onde assistir. Marcar a serie como streaming:
    aba Series > 'Definir quais sao streaming...'."""
    LARGURA = 330

    def __init__(self, master, app, logica):
        super().__init__(master, app, logica)
        self.linhas = []
        self._abas, self._montando, self.colunas, self._imgs = [], False, 0, {}
        self.var_busca = tk.StringVar()
        self.var_so_disp = tk.BooleanVar(value=True)
        self.var_cont = tk.BooleanVar(value=True)
        self.var_total = tk.StringVar()
        topo = ttk.Frame(self, padding=(10, 10, 10, 4))
        topo.pack(fill='x')
        ttk.Label(topo, text='Buscar:').pack(side='left')
        ttk.Entry(topo, textvariable=self.var_busca, width=26).pack(side='left', padx=6)
        self.var_busca.trace_add('write', lambda *_: self.desenhar())
        ttk.Button(topo, text='Atualizar', command=self.recarregar).pack(side='left')
        ttk.Checkbutton(topo, text='So os disponiveis para assistir', variable=self.var_so_disp,
                        command=self.desenhar).pack(side='left', padx=(14, 0))
        ttk.Checkbutton(topo, text='Contar nas estatisticas do mes', variable=self.var_cont).pack(side='left', padx=10)
        ttk.Button(topo, text='Definir quais sao streaming...', command=self.definir_streaming).pack(side='left', padx=(10, 0))
        ttk.Label(self, textvariable=self.var_total, font=('Segoe UI', 10, 'bold'), padding=(10, 0, 10, 2)).pack(fill='x')
        self.abas_grupo = ttk.Notebook(self)
        self.abas_grupo.pack(fill='x', padx=10)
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
        self.canvas.bind('<Configure>', self._ao_redimensionar)
        self.canvas.bind('<Enter>', lambda e: self.canvas.bind_all('<MouseWheel>', self._rolar))
        self.canvas.bind('<Leave>', lambda e: self.canvas.unbind_all('<MouseWheel>'))
        ttk.Label(self, text='Para uma serie aparecer aqui: "Definir quais sao streaming..." (aqui ou na aba Series).',
                  padding=(10, 0)).pack(anchor='w')
        self.rodape()

    def _rolar(self, e):
        self.canvas.yview_scroll(-1 if e.delta > 0 else 1, 'units')

    def _ao_redimensionar(self, e):
        self.canvas.itemconfigure(self.janela, width=e.width)
        if max(1, e.width // (self.LARGURA + 12)) != self.colunas:
            self.desenhar()

    def recarregar(self):
        db = self.db
        try:
            cfg = pdb.ler_dict(db, 'config')
            marcadas = self._ler_lista('series_streaming')
            with pdb.conexao(db) as c:
                grupos = {r['chave']: (r['serie'], r['valor']) for r in c.execute('SELECT chave, serie, valor FROM grupos WHERE ativo = 1')}
            ultimos, info = pdb.ler_dict(db, 'ultimos_vistos'), pdb.ler_series_info(db)
            cal, stream = pdb.ler_calendario(db), pdb.ler_streaming(db)
        except (OSError, ValueError) as e:
            self.var_msg.set(f'Erro ao ler o banco: {e}')
            return
        bib = getattr(self.app, 'biblioteca', None)
        if bib is not None and not getattr(bib, 'posters', None):
            try:
                bib.carregar_jf()                          # poster/nota/ano que o Jellyfin ja trouxe (so leitura do banco)
            except Exception:
                pass
        self.linhas = []
        for k in sorted(marcadas):
            if k not in grupos or (info.get(k) or {}).get('status', 'acompanhando') != 'acompanhando':
                continue
            nome, grupo = grupos[k]
            m = re.match(r'^S(\d+)E(\d+)$', (ultimos.get(k) or '').strip(), re.I)
            vt = (int(m.group(1)), int(m.group(2))) if m and (m.group(1), m.group(2)) != ('00', '00') else None
            try:
                cont = {int(a): int(b) for a, b in json.loads(cfg.get('temporadas_' + k) or '{}').items()}
            except (ValueError, TypeError, AttributeError):
                cont = {}
            prox, texto, disp = ext.proximo_streaming(vt, cal.get(k), cont)
            self.linhas.append({'chave': k, 'serie': nome, 'grupo': grupo, 'vt': vt, 'prox': prox, 'texto': texto, 'disp': disp,
                                'onde': ext.provedores_curtos((stream.get(k) or {}).get('provedores') or '', 4)})
        self.linhas.sort(key=lambda x: (0 if x['disp'] else 1, x['serie'].lower()))
        self._montar_abas_grupo()
        self.desenhar()

    def _grupo_atual(self):
        try:
            i = self.abas_grupo.index(self.abas_grupo.select())
        except tk.TclError:
            return None
        return self._abas[i - 1] if 0 < i <= len(self._abas) else None

    def _montar_abas_grupo(self):
        cont = {}
        for x in self.linhas:
            cont[x['grupo']] = cont.get(x['grupo'], 0) + 1
        nomes = sorted(cont, key=lambda n: (n.lower() != 'eu', n.lower() != 'eu e esposa', n.lower()))
        atual = self._grupo_atual()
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
            self.abas_grupo.tab(0, text=f'Todos ({len(self.linhas)})')
            for i, g in enumerate(nomes, start=1):
                self.abas_grupo.tab(i, text=f'{g} ({cont[g]})')
        finally:
            self._montando = False

    def desenhar(self):
        for w in self.area.winfo_children():
            w.destroy()
        busca, grupo = self.var_busca.get().strip().lower(), self._grupo_atual()
        lista = [x for x in self.linhas if busca in x['serie'].lower() and (grupo is None or x['grupo'] == grupo)]
        ocultas = 0
        if self.var_so_disp.get():
            ocultas = sum(1 for x in lista if not x['disp'])
            lista = [x for x in lista if x['disp']]
        self.colunas = max(1, self.canvas.winfo_width() // (self.LARGURA + 12))
        for i in range(self.colunas):
            self.area.columnconfigure(i, weight=1, uniform='cartao')
        for n, x in enumerate(lista):
            self._cartao(x).grid(row=n // self.colunas, column=n % self.colunas, padx=6, pady=6, sticky='nsew')
        if not lista:                                           # lista vazia: explica o motivo em vez de deixar a tela em branco
            if ocultas:
                txt = f'Nenhuma serie com episodio novo para assistir agora.{chr(10)}{ocultas} serie(s) estao ocultas pelo filtro.{chr(10)}Desmarque "So os disponiveis para assistir" para ve-las.'
            elif busca:
                txt = 'Nenhuma serie encontrada para essa busca.'
            else:
                txt = 'Nenhuma serie de streaming aqui.'
            ttk.Label(self.area, text=txt, font=('Segoe UI', 12), justify='center', padding=40).grid(row=0, column=0, columnspan=self.colunas, sticky='ew')
        disp = sum(1 for x in self.linhas if x['disp'])
        self.var_total.set(f'{disp} serie(s) com episodio para assistir agora   |   {len(self.linhas)} serie(s) de streaming')
        self.var_msg.set(f'{len(lista)} serie(s) na tela' + (f' ({ocultas} sem episodio novo, ocultas: desmarque "So os disponiveis")' if ocultas else '')
                         + (f' em "{grupo}"' if grupo else '') + f'.  Atualizado as {datetime.now():%H:%M:%S}.')

    def _cartao(self, x):
        bib = getattr(self.app, 'biblioteca', None)
        c = ttk.Frame(self.area, relief='solid', borderwidth=3 if x['disp'] else 1, padding=10)
        img = bib._poster(x['serie']) if bib is not None else None
        col = 0
        if img is not None:
            tk.Label(c, image=img, borderwidth=0).grid(row=0, column=0, sticky='n', padx=(0, 10))
            col = 1
        corpo = ttk.Frame(c)
        corpo.grid(row=0, column=col, sticky='nw')
        larg = self.LARGURA - 24 - ((getattr(bib, 'POSTER_L', 110) + 10) if img is not None else 0)
        sr = (bib.jf_series.get(ext.chave_serie(x['serie'])) if bib is not None else None) or {}
        ttk.Label(corpo, text=('♥ ' if sr.get('favorita') else '') + x['serie'], font=('Segoe UI', 11, 'bold'),
                  wraplength=larg, justify='left').pack(anchor='w')
        info = [t for t in (str(sr['ano']) if sr.get('ano') else '', {'Continuing': 'em exibicao', 'Ended': 'encerrada'}.get(sr.get('situacao') or '', ''),
                            f"nota {sr['nota']:.1f}" if sr.get('nota') else '') if t]
        if info:
            ttk.Label(corpo, text='  ·  '.join(info), foreground=CINZA, wraplength=larg).pack(anchor='w')
        t, e = x['prox']
        ttk.Label(corpo, text=f'Temporada {t}  ·  Episodio {e}').pack(anchor='w', pady=(4, 2))
        if x['disp']:
            ttk.Label(corpo, text='>> PROXIMO A ASSISTIR', foreground=AZUL, font=('Segoe UI', 9, 'bold')).pack(anchor='w', pady=(0, 2))
            if '(' in x['texto']:
                ttk.Label(corpo, text=x['texto'].split('(', 1)[1].rstrip(')').capitalize(), foreground=CINZA, wraplength=larg).pack(anchor='w')
        else:
            ttk.Label(corpo, text=x['texto'], foreground=CINZA, wraplength=larg).pack(anchor='w')
        ttk.Label(corpo, text='Ultimo visto: ' + (ext.se_txt(*x['vt']) if x['vt'] else '-'), foreground=CINZA).pack(anchor='w')
        if x['onde']:
            ttk.Label(corpo, text='Onde assistir: ' + x['onde'], foreground=CINZA, wraplength=larg).pack(anchor='w')
        var = tk.BooleanVar(value=False)
        cb = ttk.Checkbutton(corpo, text='Assistida', variable=var, command=lambda: self.marcar_proximo(x, var))
        if not x['disp']:
            cb.state(['disabled'])
        cb.pack(anchor='w', pady=(6, 0))
        bt = ttk.Frame(corpo)
        bt.pack(anchor='w', pady=(4, 0))
        ttk.Button(bt, text='Temporadas...', command=lambda: self.mais_opcoes(x)).pack(side='left')
        ttk.Button(bt, text='Elenco...', command=lambda: abrir_elenco(self, x['serie'])).pack(side='left', padx=(6, 0))
        return c

    def marcar_proximo(self, r, var=None):
        if not r or not r['disp'] or not r['prox']:
            self.var_msg.set('O proximo episodio ainda nao foi lancado.')
            if var is not None:
                var.set(False)
            return
        t, e = r['prox']
        db = self.db
        try:
            pdb.backup_tabela(db, 'ultimos_vistos')
            pdb.salvar_linha(db, 'ultimos_vistos', r['serie'], f'S{t:02d}E{e:02d}', 1, None)
            if self.var_cont.get():
                pdb.registrar_assistidas(db, r['serie'], t, e, [('(streaming)', '(streaming)')])
        except (OSError, ValueError) as ex:
            self.var_msg.set(f'Nao gravou: {ex}')
            return
        self.recarregar()
        try:
            self.app.aba_series.recarregar()
        except Exception:
            pass
        self.var_msg.set(f"{r['serie']} {ext.se_txt(t, e)}: marcada como assistida.  " + self.var_msg.get())

    def definir_streaming(self):
        """Marca/desmarca varias series como 'vistas por streaming', sem mexer em episodios."""
        db = self.db
        try:
            with pdb.conexao(db) as c:
                todas = [(r['chave'], r['serie']) for r in c.execute(
                    'SELECT chave, serie FROM grupos WHERE ativo = 1 ORDER BY serie COLLATE NOCASE')]
        except (OSError, ValueError) as e:
            self.var_msg.set(f'Erro ao ler as series: {e}')
            return
        win = tk.Toplevel(self)
        win.title('Quais series sao streaming')
        win.transient(self.winfo_toplevel())
        _posicionar(win, 460, 600)
        try:
            ico = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'icone.ico')
            if os.path.exists(ico):
                win.iconbitmap(ico)
        except tk.TclError:
            pass
        ttk.Label(win, text='Selecione as series (Ctrl/Shift para varias) e use os botoes. [STREAMING] = ja marcada.', padding=8,
                  wraplength=430).pack(anchor='w')
        quadro = ttk.Frame(win, padding=(8, 0))
        quadro.pack(fill='both', expand=True)
        lista = tk.Listbox(quadro, selectmode='extended', font=('Segoe UI', 10), exportselection=False)
        sb = ttk.Scrollbar(quadro, orient='vertical', command=lista.yview)
        lista.configure(yscrollcommand=sb.set)
        lista.pack(side='left', fill='both', expand=True)
        sb.pack(side='right', fill='y')
        var_r = tk.StringVar()
        ttk.Label(win, textvariable=var_r, padding=(8, 4), wraplength=430).pack(anchor='w')

        def desenhar():
            marc = self._ler_lista('series_streaming')
            sel = lista.curselection()
            lista.delete(0, 'end')
            for k, n in todas:
                lista.insert('end', ('[STREAMING] ' if k in marc else '[ ]              ') + n)
            for i in sel:
                lista.selection_set(i)

        def aplicar(ligar):
            idx = lista.curselection()
            if not idx:
                var_r.set('Selecione ao menos uma serie.')
                return
            marc = self._ler_lista('series_streaming')
            for i in idx:
                (marc.add if ligar else marc.discard)(todas[i][0])
            try:
                pdb.gravar_config(db, 'series_streaming', '|'.join(sorted(marc)))
            except (OSError, ValueError) as ex:
                var_r.set(f'Nao gravou: {ex}')
                return
            var_r.set(f'{len(idx)} serie(s) ' + ('marcada(s) como streaming.' if ligar else 'tirada(s) do streaming.'))
            desenhar()
            self.recarregar()
            try:
                self.app.aba_series.recarregar()
            except Exception:
                pass

        linha = ttk.Frame(win, padding=8)
        linha.pack(fill='x')
        ttk.Button(linha, text='Marcar como streaming', command=lambda: aplicar(True)).pack(side='left')
        ttk.Button(linha, text='Tirar do streaming', command=lambda: aplicar(False)).pack(side='left', padx=6)
        ttk.Button(linha, text='Fechar', command=win.destroy).pack(side='left')
        desenhar()

    def mais_opcoes(self, r):
        aba = self.app.aba_series
        aba.recarregar()
        iid = next((i for i, x in aba.por_iid.items() if x['chave'] == r['chave']), None)
        if not iid:
            self.var_msg.set('Nao achei a serie na aba Series.')
            return
        aba.arv.selection_set(iid)
        aba.marcar_streaming()


class AbaQualidade(_Base):
    """Verifica a biblioteca: episodios faltando, videos duplicados e episodios que ja foram vistos mas continuam no disco.
    Nada e apagado sozinho: voce seleciona e confirma."""

    def __init__(self, master, app, logica):
        super().__init__(master, app, logica)
        self.itens = {}
        self.fila = queue.Queue()
        self.ocupado = False
        barra = ttk.Frame(self, padding=(10, 10, 10, 4))
        barra.pack(fill='x')
        ttk.Button(barra, text='Verificar', command=self.recarregar).pack(side='left')
        self.btn_remover = ttk.Button(barra, text='Remover selecionados', command=self.remover)
        self.btn_remover.pack(side='left', padx=6)
        self.btn_legenda = ttk.Button(barra, text='Baixar legenda dos selecionados', command=self.baixar_legendas)
        self.btn_legenda.pack(side='left')
        ttk.Button(barra, text='Copiar nome', command=self.copiar_nome).pack(side='left', padx=6)
        barra2 = ttk.Frame(self, padding=(10, 0, 10, 4))
        barra2.pack(fill='x')
        ttk.Label(barra2, text='Selecionar:').pack(side='left')
        ttk.Button(barra2, text='faltando', command=lambda: self.selecionar_tipo('Faltando')).pack(side='left', padx=6)
        ttk.Button(barra2, text='sem legenda', command=lambda: self.selecionar_tipo('Sem legenda')).pack(side='left', padx=6)
        ttk.Button(barra2, text='duplicados', command=lambda: self.selecionar_tipo('Duplicado')).pack(side='left')
        ttk.Button(barra2, text='ja vistos', command=lambda: self.selecionar_tipo('Ja visto')).pack(side='left', padx=6)
        ttk.Button(barra2, text='liberar espaco (duplicados + ja vistos)', command=self.selecionar_espaco).pack(side='left')
        ttk.Label(self, text='Faltando: um episodio por linha (buracos entre o proximo a ver e o ultimo que esta na pasta); da para baixar a legenda '
                             'mesmo sem o video (ela fica na pasta da serie com o nome padrao) e usar Copiar nome para nomear o video quando chegar. Sem legenda: video pronto sem .srt '
                             '(selecione e use Baixar legenda: tenta o Legendas.net e, se nao achar, o SubDL; precisa de LEGENDAS_EMAIL/LEGENDAS_SENHA e/ou SUBDL_API_KEY no .env). Duplicado: mais de um video do '
                             'mesmo episodio (fica o MAIOR arquivo; os menores vao para remover). Ja visto: episodio no ou antes do ultimo visto que '
                             'ainda esta na pasta. Remover usa a Lixeira se "Enviar para a Lixeira" estiver ligado em Para assistir.',
                  padding=(10, 0), wraplength=950).pack(fill='x')
        quadro = ttk.Frame(self, padding=(10, 6))
        quadro.pack(fill='both', expand=True)
        self.arv = _tabela(quadro, [('tipo', 'Tipo', 80), ('serie', 'Serie', 220), ('ep', 'Episodio', 140),
                                    ('detalhe', 'Detalhe', 420), ('tam', 'Tamanho', 90)], 16, multiplo=True)
        self.arv.quadro.pack(fill='both', expand=True)
        self.rodape()

    def recarregar(self):
        L = self.logica
        try:
            eps = L.listar_biblioteca(self.app.pasta)
            ultimos = L.ler_ultimos_vistos(self.app.pasta, eps)
        except OSError as e:
            self.var_msg.set(f'Erro ao ler a pasta: {e}')
            return
        self.arv.delete(*self.arv.get_children())
        self.itens = {}
        n = 0

        def add(tipo, serie, ep, detalhe, tam, arquivos, tag, extra=None):
            nonlocal n
            iid = f'q{n}'
            n += 1
            self.itens[iid] = {'tipo': tipo, 'arquivos': arquivos, 'ep': extra}
            self.arv.insert('', 'end', iid=iid, tags=(tag,) if tag else (), values=(
                tipo, serie, ep, detalhe, ext.tamanho_humano(tam) if tam else ''))
        por_serie = {}
        for e in eps:
            if e['tem_video']:
                por_serie.setdefault(e['serie'].lower(), []).append(e)
        faltas = 0
        try:
            hist = pdb.ler_legenda_auto(self.db)
        except Exception:
            hist = {}

        def rel_baixada(serie, t, e_):
            r = (hist.get(f'{serie.lower()}|{t}|{e_}') or {}).get('resultado') or ''
            return r.replace('baixada ', '', 1) if r.startswith('baixada') else ''
        for k, lst in sorted(por_serie.items(), key=lambda kv: kv[1][0]['serie'].lower()):
            v = ultimos.get(k)
            f = ext.faltantes(lst, (v['s'], v['e']) if v else None)
            for t, e_ in f:
                faltas += 1
                serie = lst[0]['serie']
                pasta_dest = os.path.join(self.app.pasta, L.nome_seguro(lst[0]['grupo']))
                if L.pasta_por_serie(self.app.pasta):
                    pasta_dest = os.path.join(pasta_dest, L.nome_seguro(serie))
                destino = os.path.join(pasta_dest, f'{serie} {ext.se_txt(t, e_)}.srt')
                ja = os.path.exists(destino)
                add('Faltando', serie, ext.se_txt(t, e_),
                    ('sem video; legenda JA baixada ' + (rel_baixada(serie, t, e_) or '(na pasta da serie)')) if ja
                    else 'sem video (da para baixar so a legenda)',
                    0, [], 'novo', extra={'serie': serie, 'grupo': lst[0]['grupo'], 'temporada': t, 'episodio': e_,
                                          'video': None, 'destino': destino, 'ja_tem': ja})
        sem_leg = ext.candidatos_legenda(eps, set(), {}, 0)       # todas as series, mesmo as pausadas: a escolha e sua
        for c in sem_leg:
            add('Sem legenda', c['serie'], ext.se_txt(c['temporada'], c['episodio']), os.path.basename(c['video']),
                _tam_arquivo(c['video']), [], '', extra=c)
        dups = ext.duplicados(eps)
        for d in dups:
            add('Duplicado', d['serie'], d['ep'],
                'manter: ' + os.path.basename(d['manter'][0]) + ' (' + ext.tamanho_humano(d['manter'][1]) + ')  |  remover: ' +
                ', '.join(os.path.basename(a) for a, _t in d['remover']),
                sum(t for _a, t in d['remover']), [a for a, _t in d['remover']], 'vazio')
        for q in ext.qualidade_baixa(eps):
            add('Qualidade', q['serie'], q['ep'], f"{q['motivo']}: {os.path.basename(q['arquivo'])} (so aviso: nada e removido sozinho)",
                q['tamanho'], [], '')
        vistos = ext.ja_vistos_no_disco(eps, ultimos)
        for v in vistos:
            add('Ja visto', v['serie'], v['ep'], f"ultimo visto {v['visto']}; arquivos: " +
                ', '.join(os.path.basename(a) for a in v['arquivos']), v['tamanho'], v['arquivos'], 'inativa')
        baixa = sum(1 for v in self.itens.values() if v['tipo'] == 'Qualidade')
        libera = sum(t for d in dups for _a, t in d['remover']) + sum(v['tamanho'] for v in vistos)
        self.var_msg.set(f'{faltas} episodio(s) faltando, {len(sem_leg)} sem legenda, {len(dups)} duplicado(s), '
                         f'{len(vistos)} ja visto(s) no disco, {baixa} de qualidade baixa.  Da para liberar {ext.tamanho_humano(libera)} '
                         f'(duplicados + ja vistos).  Verificado as {datetime.now():%H:%M:%S}.')

    # ---- baixar legendas dos episodios selecionados (Legendas.net, em segundo plano)
    def baixar_legendas(self):
        if self.ocupado:
            return
        L = self.logica
        cands = [self.itens[i]['ep'] for i in self.arv.selection() if i in self.itens and self.itens[i].get('ep')]
        if not cands:
            self.var_msg.set('Selecione linhas "Faltando" ou "Sem legenda" (botoes em Selecionar).')
            return
        ja = [c for c in cands if c.get('ja_tem')]
        cands = [c for c in cands if not c.get('ja_tem')]
        if not cands:
            self.var_msg.set(f'A legenda desse(s) {len(ja)} episodio(s) ja foi baixada (esta na pasta da serie).')
            return
        envs = self.envs()
        email, senha = L.legendas_serie.credenciais(envs) if L.legendas_serie else ('', '')
        subdl = ext.subdl_cfg(envs)
        if not (email and senha) and not subdl:
            self.var_msg.set('Defina LEGENDAS_EMAIL e LEGENDAS_SENHA (Legendas.net) ou SUBDL_API_KEY no .env e tente de novo.')
            return
        db = self.db
        estado = pdb.ler_estado(db)
        self.ocupado = True
        self.btn_legenda.configure(state='disabled')
        self.btn_remover.configure(state='disabled')
        self.var_msg.set(f'Procurando legenda de {len(cands)} episodio(s) (cerca de 2 s cada)...')
        threading.Thread(target=self._trabalho_legendas, args=(db, (email, senha), cands, estado, subdl), daemon=True).start()
        self.after(300, self._esperar_legendas)

    def _trabalho_legendas(self, db, cred, cands, estado, subdl):
        resumo = {}
        try:
            L = self.logica
            cli = L.legendas_serie.Cliente(*cred) if (L.legendas_serie and cred[0] and cred[1]) else None
            baixadas, novos = ext.baixar_legendas_auto(db, cli, cands, estado, maximo=len(cands), subdl=subdl, resumo=resumo)
            if novos:
                pdb.gravar_estado(db, novos)
            self.fila.put(('fim', len(cands), baixadas, None, resumo))
        except Exception as e:
            self.logica.registrar_erro(self.app.pasta, 'qualidade: baixar legendas', str(e))
            self.fila.put(('fim', len(cands), [], str(e), resumo))

    def _esperar_legendas(self):
        try:
            _, total, baixadas, erro, resumo = self.fila.get_nowait()
        except queue.Empty:
            self.after(300, self._esperar_legendas)
            return
        self.ocupado = False
        self.btn_legenda.configure(state='normal')
        self.btn_remover.configure(state='normal')
        self.recarregar()
        fontes = ', '.join(f'{k} {v}' for k, v in (resumo.get('fontes') or {}).items())
        texto = f'{len(baixadas)} legenda(s) baixada(s) de {total}' + (f' ({fontes}).' if fontes else '.')
        rels = resumo.get('releases') or []
        if rels:
            texto += '  Release: ' + '; '.join(f'{ep} {rel or "?"} ({fonte})' for _s, ep, fonte, rel in rels[:3]) + \
                     (f' (+{len(rels) - 3})' if len(rels) > 3 else '') + '.'
        if resumo.get('avisos'):
            texto += '  Avisos: ' + '; '.join(resumo['avisos'][:3]) + '.'
        if erro:
            texto += f'  Parou com erro: {erro}'
        elif len(baixadas) < total:
            texto += '  As demais ainda nao tem legenda no Legendas.net (tente de novo mais tarde).'
        self.var_msg.set(texto)
        if baixadas:
            self.app.biblioteca.atualizar()
            self.app.rescan_jellyfin()

    def selecionar_tipo(self, tipo):
        ids = [i for i, v in self.itens.items() if v['tipo'] == tipo]
        self.arv.selection_set(ids)
        dica = {'Faltando': 'Use Baixar legenda ou Copiar nome.', 'Sem legenda': 'Use Baixar legenda.'}.get(
            tipo, 'Clique em Remover selecionados para apagar.')
        self.var_msg.set(f'{len(ids)} linha(s) "{tipo}" selecionada(s). {dica}')

    def selecionar_espaco(self):
        ids = [i for i, v in self.itens.items() if v['tipo'] in ('Duplicado', 'Ja visto')]
        self.arv.selection_set(ids)
        self.var_msg.set(f'{len(ids)} linha(s) selecionada(s) (duplicados + ja vistos). Confira e clique em Remover selecionados.')

    def copiar_nome(self):
        """Copia para a area de transferencia o nome padrao do episodio (sem extensao), um por linha."""
        nomes = []
        for i in self.arv.selection():
            it = self.itens.get(i)
            if not it:
                continue
            e = it.get('ep')
            if e and e.get('video'):
                nomes.append(os.path.splitext(os.path.basename(e['video']))[0])
            elif e:
                nomes.append(f"{e['serie']} {ext.se_txt(e['temporada'], e['episodio'])}")
            else:
                v = self.arv.item(i, 'values')
                nomes.append(f'{v[1]} {v[2]}')
        if not nomes:
            self.var_msg.set('Selecione uma ou mais linhas para copiar o nome.')
            return
        self.clipboard_clear()
        self.clipboard_append('\n'.join(nomes))
        self.var_msg.set('Copiado: ' + (nomes[0] if len(nomes) == 1 else f'{len(nomes)} nomes (um por linha)'))

    def remover(self):
        sel = [i for i in self.arv.selection() if i in self.itens and self.itens[i]['arquivos']]
        if not sel:
            self.var_msg.set('Selecione linhas Duplicado ou Ja visto (as de Faltando nao tem o que remover).')
            return
        caminhos = [a for i in sel for a in self.itens[i]['arquivos']]
        lixeira = self.app.biblioteca.var_lixeira.get()
        destino = 'enviados para a Lixeira' if lixeira else 'EXCLUIDOS DEFINITIVAMENTE'
        lista = '\n'.join('  - ' + os.path.basename(a) for a in caminhos[:15]) + (f'\n  ... e mais {len(caminhos) - 15}' if len(caminhos) > 15 else '')
        if not messagebox.askyesno('Remover arquivos', f'{len(caminhos)} arquivo(s) serao {destino}:\n{lista}\n\nContinuar?'):
            return
        removidos, erros = self.logica.remover_arquivos(self.app.pasta, caminhos, lixeira)
        self.recarregar()
        self.app.biblioteca.atualizar()
        self.var_msg.set(f'{len(removidos)} arquivo(s) removido(s).  ' + self.var_msg.get())
        if erros:
            messagebox.showwarning('Alguns arquivos nao foram removidos', '\n'.join(erros))
        self.app.rescan_jellyfin()


# ====================================================================== sincronia de legenda
def dialogo_sincronia(pai, app, logica):
    """Escolhe um .srt e soma/subtrai segundos de todos os tempos (guarda a copia original em backups_legendas)."""
    caminho = filedialog.askopenfilename(parent=pai, title='Legenda (.srt) para ajustar', initialdir=app.pasta,
                                         filetypes=[('Legendas', '*.srt'), ('Todos', '*.*')])
    if not caminho:
        return
    try:
        inicio, fala = ext.primeira_fala(caminho)
    except OSError as e:
        messagebox.showerror('Legenda', str(e), parent=pai)
        return
    if not inicio:
        messagebox.showwarning('Legenda', 'Nao parece uma legenda .srt (nenhum tempo encontrado).', parent=pai)
        return
    jan = tk.Toplevel(pai)
    jan.title('Ajustar sincronia da legenda')
    jan.geometry('560x330')
    jan.transient(pai.winfo_toplevel())
    ttk.Label(jan, text=os.path.basename(caminho), font=('Segoe UI', 10, 'bold'), padding=(12, 10, 12, 2), wraplength=520).pack(anchor='w')
    ttk.Label(jan, text=f'Primeira fala: {inicio}\n{fala[:160]}', padding=(12, 2), wraplength=520, justify='left').pack(anchor='w')
    ttk.Label(jan, text='Positivo = a legenda aparece MAIS TARDE (use se ela aparece antes da fala).\n'
                        'Negativo = a legenda aparece MAIS CEDO (use se ela aparece depois da fala).',
              padding=(12, 8), wraplength=520, justify='left').pack(anchor='w')
    f = ttk.Frame(jan, padding=(12, 2))
    f.pack(anchor='w')
    var = tk.DoubleVar(value=0.0)
    ttk.Label(f, text='Segundos:').pack(side='left')
    ttk.Spinbox(f, from_=-600, to=600, increment=0.5, format='%.1f', width=8, textvariable=var).pack(side='left', padx=6)
    var_res = tk.StringVar()
    ttk.Label(jan, textvariable=var_res, padding=(12, 8), wraplength=520).pack(anchor='w')

    def aplicar():
        try:
            seg = float(var.get())
        except (tk.TclError, ValueError):
            var_res.set('Informe um numero de segundos (ex.: 2.5 ou -1.5).')
            return
        if seg == 0:
            var_res.set('Informe um valor diferente de zero.')
            return
        try:
            n = ext.deslocar_srt(caminho, seg, os.path.join(logica.dir_cfg(app.pasta), 'backups_legendas'))
        except (OSError, ValueError) as e:
            var_res.set(f'Nao ajustou: {e}')
            return
        novo, _ = ext.primeira_fala(caminho)
        var_res.set(f'{n} fala(s) ajustada(s) em {seg:+.1f} s. Primeira fala agora: {novo}. A copia original ficou em backups_legendas.')
        app.rescan_jellyfin()
    ttk.Button(jan, text='Aplicar', command=aplicar).pack(anchor='w', padx=12)
