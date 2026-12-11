"""Telas de manutencao do Padronizar series (aba "Manutencao"): series/grupos, padrao de nome, ultimos vistos,
assistidos, configuracao e backups. Tudo le e grava no banco (padronizar_db.py). So tkinter da biblioteca padrao.

`app` = janela principal (tem .pasta e .atualizar()); `logica` = modulo do programa (formatar_serie, PADRAO, ler_config,
banco, EXTENSOES, nome_seguro)."""
import os
import queue
import re
import shutil
import threading
import tkinter as tk
from datetime import datetime
from tkinter import filedialog, messagebox, ttk

import padronizar_avisos as av
import padronizar_db as pdb
import padronizar_extras as ext
from padronizar_cores import LARANJA, NEGRITO
try:
    import padronizar_trakt as trk
except ImportError:
    trk = None

GRUPOS_SUGERIDOS = ('Eu', 'Eu e Esposa')


def _tabela(master, colunas, altura=10, multiplo=False):
    """Treeview com barra de rolagem. colunas = [(id, titulo, largura)]. Devolve a arvore (o frame esta em .quadro)."""
    quadro = ttk.Frame(master)
    arv = ttk.Treeview(quadro, columns=[c[0] for c in colunas], show='headings', height=altura,
                       selectmode='extended' if multiplo else 'browse')
    for cid, titulo, larg in colunas:
        arv.heading(cid, text=titulo)
        arv.column(cid, width=larg, anchor='w')
    sb = ttk.Scrollbar(quadro, orient='vertical', command=arv.yview)
    arv.configure(yscrollcommand=sb.set)
    arv.pack(side='left', fill='both', expand=True)
    sb.pack(side='left', fill='y')
    arv.quadro = quadro
    arv.tag_configure('pendente', foreground=LARANJA, font=NEGRITO)
    return arv


class _Aba(ttk.Frame):
    def __init__(self, master, tela):
        super().__init__(master, padding=8)
        self.tela = tela
        self.app = tela.app
        self.logica = tela.logica

    @property
    def db(self):
        self.logica.garantir_config(self.app.pasta)
        return self.logica.banco(self.app.pasta)

    def msg(self, texto):
        self.tela.var_msg.set(texto)

    def recarregar(self):
        pass

    def depois_de_mudar(self):
        """Grupos/excecoes mudaram: a aba Padronizar le a pasta de novo com as regras novas."""
        try:
            self.app.atualizar()
        except Exception:
            pass


class _AbaCadastro(_Aba):
    """Base para as tabelas 'nome = valor' (grupos, excecoes, ultimos vistos): lista + formulario."""
    TABELA = ''

    def __init__(self, master, tela):
        super().__init__(master, tela)
        self.linhas = {}           # iid -> dict da linha
        self.chave_sel = None
        self.var_nome = tk.StringVar()
        self.var_valor = tk.StringVar()

    def selecionar(self, _e=None):
        sel = self.arv.selection()
        if not sel or sel[0] not in self.linhas:
            return
        r = self.linhas[sel[0]]
        self.chave_sel = r['chave']
        self.preencher(r)

    def preencher(self, r):
        self.var_nome.set(r['serie'])
        self.var_valor.set(r['valor'])

    def novo(self):
        self.chave_sel = None
        self.var_nome.set('')
        self.var_valor.set('')
        self.arv.selection_remove(self.arv.selection())

    def excluir(self):
        if not self.chave_sel:
            self.msg('Selecione uma linha na lista para excluir.')
            return
        if not messagebox.askyesno('Excluir', f'Excluir "{self.var_nome.get()}"?\n(o texto anterior fica em Backups)'):
            return
        db = self.db
        pdb.backup_tabela(db, self.TABELA)       # guarda o estado antes, como a edicao em texto
        pdb.excluir_linha(db, self.TABELA, self.chave_sel)
        self.novo()
        self.recarregar()
        self.msg('Linha excluida.')
        self.depois_de_mudar()


class AbaGrupos(_AbaCadastro):
    TABELA = 'grupos'

    def __init__(self, master, tela):
        super().__init__(master, tela)
        ttk.Label(self, text='Em qual grupo (pasta) cada serie fica. Serie nova aparece como "Pendente": escolha o grupo e salve.',
                  wraplength=900).pack(anchor='w')
        self.arv = _tabela(self, [('serie', 'Serie', 360), ('grupo', 'Grupo', 200), ('sit', 'Situacao', 200)], 12)
        self.arv.quadro.pack(fill='both', expand=True, pady=6)
        self.arv.bind('<<TreeviewSelect>>', self.selecionar)
        f = ttk.Frame(self)
        f.pack(fill='x')
        ttk.Label(f, text='Serie:').pack(side='left')
        ttk.Entry(f, textvariable=self.var_nome, width=34).pack(side='left', padx=6)
        ttk.Label(f, text='Grupo:').pack(side='left')
        self.cb = ttk.Combobox(f, textvariable=self.var_valor, width=22, values=GRUPOS_SUGERIDOS)
        self.cb.pack(side='left', padx=6)
        ttk.Button(f, text='Salvar', command=self.salvar).pack(side='left')
        ttk.Button(f, text='Novo', command=self.novo).pack(side='left', padx=6)
        ttk.Button(f, text='Excluir', command=self.excluir).pack(side='left')

    def recarregar(self):
        self.arv.delete(*self.arv.get_children())
        self.linhas = {}
        grupos = set(GRUPOS_SUGERIDOS)
        for i, r in enumerate(pdb.listar(self.db, 'grupos')):
            pend = (not r['ativo']) or r['valor'].strip('? ') == ''
            iid = f'g{i}'
            self.linhas[iid] = r
            self.arv.insert('', 'end', iid=iid, tags=('pendente',) if pend else (),
                            values=(r['serie'], '' if pend else r['valor'], 'Pendente (sem grupo)' if pend else 'Ativa'))
            if not pend:
                grupos.add(r['valor'])
        self.cb.configure(values=sorted(grupos, key=lambda n: (n.lower() != 'eu', n.lower() != 'eu e esposa', n.lower())))

    def preencher(self, r):
        self.var_nome.set(r['serie'])
        self.var_valor.set('' if (not r['ativo'] or r['valor'].strip('? ') == '') else r['valor'])

    def salvar(self):
        nome, grupo = self.var_nome.get().strip(), self.var_valor.get().strip()
        if not nome or not grupo or self.logica.nome_seguro(grupo) != grupo:
            self.msg('Informe a serie e um grupo valido (sem caracteres como \\ / : * ? " < > |).')
            return
        db = self.db
        pdb.backup_tabela(db, 'grupos')
        pdb.salvar_linha(db, 'grupos', nome, grupo, 1, self.chave_sel)
        self.chave_sel = nome.lower()
        self.recarregar()
        self.msg(f'"{nome}" agora esta no grupo "{grupo}".')
        self.depois_de_mudar()


class AbaPadraoNome(_AbaCadastro):
    TABELA = 'excecoes'

    def __init__(self, master, tela):
        super().__init__(master, tela)
        ttk.Label(self, text='O nome da serie sai do arquivo automaticamente (pontos viram espaco, Primeira Letra Maiuscula). '
                             'Cadastre aqui so o que a regra automatica erra: nome automatico (minusculas) = nome correto.',
                  wraplength=900).pack(anchor='w')
        self.arv = _tabela(self, [('chave', 'Nome automatico (minusculas)', 330), ('nome', 'Nome correto', 330)], 7)
        self.arv.quadro.pack(fill='both', expand=True, pady=6)
        self.arv.bind('<<TreeviewSelect>>', self.selecionar)
        f = ttk.Frame(self)
        f.pack(fill='x')
        ttk.Label(f, text='Automatico:').pack(side='left')
        ttk.Entry(f, textvariable=self.var_nome, width=30).pack(side='left', padx=6)
        ttk.Label(f, text='Correto:').pack(side='left')
        ttk.Entry(f, textvariable=self.var_valor, width=30).pack(side='left', padx=6)
        ttk.Button(f, text='Salvar', command=self.salvar).pack(side='left')
        ttk.Button(f, text='Novo', command=self.novo).pack(side='left', padx=6)
        ttk.Button(f, text='Excluir', command=self.excluir).pack(side='left')

        teste = ttk.LabelFrame(self, text='Testar um nome de arquivo', padding=8)
        teste.pack(fill='x', pady=(10, 0))
        self.var_teste = tk.StringVar()
        ttk.Entry(teste, textvariable=self.var_teste, width=70).pack(side='left')
        ttk.Button(teste, text='Testar', command=self.testar).pack(side='left', padx=6)
        self.var_res = tk.StringVar(value='Cole um nome, ex.: chicago.fire.s14e01.1080p.web.mkv')
        ttk.Label(self, textvariable=self.var_res, wraplength=900, justify='left').pack(anchor='w', pady=6)
        self.var_teste.trace_add('write', lambda *_: self.testar())

    def recarregar(self):
        self.arv.delete(*self.arv.get_children())
        self.linhas = {}
        for i, r in enumerate(pdb.listar(self.db, 'excecoes')):
            iid = f'e{i}'
            self.linhas[iid] = r
            self.arv.insert('', 'end', iid=iid, values=(r['chave'], r['valor']))

    def salvar(self):
        auto = re.sub(r'\s+', ' ', re.sub(r'[._]', ' ', self.var_nome.get())).strip().lower()
        certo = self.var_valor.get().strip()
        if not auto or not certo:
            self.msg('Preencha o nome automatico e o nome correto.')
            return
        db = self.db
        pdb.backup_tabela(db, 'excecoes')
        pdb.salvar_linha(db, 'excecoes', auto, certo, 1, self.chave_sel)
        self.chave_sel = auto
        self.var_nome.set(auto)
        self.recarregar()
        self.msg(f'Excecao salva: "{auto}" -> "{certo}".')
        self.testar()
        self.depois_de_mudar()

    def testar(self):
        L = self.logica
        nome = self.var_teste.get().strip()
        if not nome:
            self.var_res.set('Cole um nome, ex.: chicago.fire.s14e01.1080p.web.mkv')
            return
        base, ext = os.path.splitext(nome)
        if ext.lower() not in L.EXTENSOES:
            base, ext = nome, '.mkv'
        m = L.PADRAO.match(base)
        if not m:
            self.var_res.set('Nao reconhecido: o nome precisa ter SxxEyy (ex.: S14E01).')
            return
        db = self.db
        excecoes = pdb.ler_dict(db, 'excecoes')
        grupos = pdb.ler_dict(db, 'grupos')
        serie = L.formatar_serie(m.group(1), excecoes)
        novo = f'{serie} S{int(m.group(2)):02d}E{int(m.group(3)):02d}{ext.lower()}'
        grupo = grupos.get(serie.lower())
        if grupo and L.nome_seguro(grupo) and grupo.strip('? '):
            destino = os.path.join(L.nome_seguro(grupo), L.nome_seguro(serie), novo)
        else:
            destino = novo + '   (serie sem grupo: fica na raiz)'
        usou = ' [excecao aplicada]' if m.group(1) and re.sub(r'\s+', ' ', re.sub(r'[._]', ' ', m.group(1))).strip().lower() in excecoes else ''
        self.var_res.set(f'Serie: {serie}{usou}\nNovo nome: {novo}\nDestino: {destino}')


class AbaUltimos(_AbaCadastro):
    TABELA = 'ultimos_vistos'

    def __init__(self, master, tela):
        super().__init__(master, tela)
        ttk.Label(self, text='Ultimo episodio JA ASSISTIDO de cada serie (a aba Legendas procura os episodios seguintes). '
                             'Vale o MAIOR entre o que voce informa aqui e o historico de "Assistida" (Situacao: Informado = digitado aqui; '
                             'Pelo historico = vem das marcacoes; use "Gravar valores do historico" para fixar na tabela).',
                  wraplength=900).pack(anchor='w')
        self.arv = _tabela(self, [('serie', 'Serie', 380), ('ep', 'Ultimo visto', 140), ('sit', 'Situacao', 200)], 12)
        self.arv.quadro.pack(fill='both', expand=True, pady=6)
        self.arv.bind('<<TreeviewSelect>>', self.selecionar)
        self.var_t = tk.IntVar(value=0)
        self.var_e = tk.IntVar(value=0)
        f = ttk.Frame(self)
        f.pack(fill='x')
        ttk.Label(f, text='Serie:').pack(side='left')
        ttk.Entry(f, textvariable=self.var_nome, width=34).pack(side='left', padx=6)
        ttk.Label(f, text='Temporada:').pack(side='left')
        ttk.Spinbox(f, from_=0, to=99, width=4, textvariable=self.var_t).pack(side='left', padx=4)
        ttk.Label(f, text='Episodio:').pack(side='left')
        ttk.Spinbox(f, from_=0, to=999, width=5, textvariable=self.var_e).pack(side='left', padx=4)
        ttk.Button(f, text='Salvar', command=self.salvar).pack(side='left', padx=6)
        ttk.Button(f, text='Novo', command=self.novo).pack(side='left')
        ttk.Button(f, text='Excluir', command=self.excluir).pack(side='left', padx=6)
        ttk.Button(f, text='Adicionar series dos grupos', command=self.adicionar_series).pack(side='left', padx=(14, 0))
        ttk.Button(f, text='Gravar valores do historico', command=self.gravar_historico).pack(side='left', padx=(6, 0))

    @staticmethod
    def _se(valor):
        m = re.search(r'[sS](\d{1,2})[eE](\d{1,3})', valor or '')
        return (int(m.group(1)), int(m.group(2))) if m else (0, 0)

    def _historico(self):
        """({serie minuscula: (temporada, episodio) maior ja marcado como assistido}, {serie minuscula: nome})."""
        maior, nomes = {}, {}
        for serie, t, e in pdb.assistidas(self.db):
            try:
                te = (int(t), int(e))
            except (TypeError, ValueError):
                continue
            k = serie.lower()
            nomes[k] = min(nomes.get(k, serie), serie)
            if te > maior.get(k, (0, 0)):
                maior[k] = te
        return maior, nomes

    def recarregar(self):
        self.arv.delete(*self.arv.get_children())
        self.linhas = {}
        self.efetivo = {}                 # chave -> ((t, e), origem)
        hist, nomes_hist = self._historico()
        linhas = list(pdb.listar(self.db, 'ultimos_vistos'))
        existentes = {r['chave'] for r in linhas}
        for k, nome in nomes_hist.items():          # serie que so aparece no historico de assistidos
            if k not in existentes:
                linhas.append({'chave': k, 'serie': nome, 'valor': '', 'ativo': 0})
        for i, r in enumerate(linhas):
            t, e = self._se(r['valor']) if r['ativo'] else (0, 0)
            h = hist.get(r['chave'], (0, 0))
            if h > (t, e):
                ef, origem = h, 'Pelo historico de assistidos'
            elif (t, e) != (0, 0):
                ef, origem = (t, e), 'Informado'
            else:
                ef, origem = (0, 0), 'Nao informado'
            iid = f'u{i}'
            self.linhas[iid] = r
            self.efetivo[r['chave']] = (ef, origem)
            self.arv.insert('', 'end', iid=iid, tags=('pendente',) if ef == (0, 0) else (), values=(
                r['serie'], '-' if ef == (0, 0) else f'S{ef[0]:02d}E{ef[1]:02d}', origem))
        self.ajustar_colunas()

    def ajustar_colunas(self):
        from padronizar_ui import ajustar_colunas
        ajustar_colunas(self.arv)

    def preencher(self, r):
        (t, e), _o = self.efetivo.get(r['chave'], ((0, 0), ''))
        self.var_nome.set(r['serie'])
        self.var_t.set(t)
        self.var_e.set(e)

    def gravar_historico(self):
        """Fixa na tabela o ultimo visto que hoje so vem do historico de assistidos (guarda backup antes)."""
        db = self.db
        alvo = [(r, ef) for iid, r in self.linhas.items()
                for ef, origem in [self.efetivo[r['chave']]] if origem == 'Pelo historico de assistidos']
        if not alvo:
            self.msg('Nada a gravar: todos ja estao informados na tabela.')
            return
        pdb.backup_tabela(db, 'ultimos_vistos')
        for r, (t, e) in alvo:
            pdb.salvar_linha(db, 'ultimos_vistos', r['serie'], f'S{t:02d}E{e:02d}', 1, r['chave'] if r['valor'] else None)
        self.recarregar()
        self.msg(f'{len(alvo)} serie(s) gravada(s) com o ultimo visto do historico.')

    def novo(self):
        super().novo()
        self.var_t.set(0)
        self.var_e.set(0)

    def salvar(self):
        nome = self.var_nome.get().strip()
        try:
            t, e = int(self.var_t.get()), int(self.var_e.get())
        except (tk.TclError, ValueError):
            self.msg('Temporada e episodio precisam ser numeros.')
            return
        if not nome:
            self.msg('Informe a serie.')
            return
        db = self.db
        pdb.backup_tabela(db, 'ultimos_vistos')
        pdb.salvar_linha(db, 'ultimos_vistos', nome, f'S{t:02d}E{e:02d}', 1 if (t, e) != (0, 0) else 0, self.chave_sel)
        self.chave_sel = nome.lower()
        self.recarregar()
        self.msg(f'{nome}: ultimo visto S{t:02d}E{e:02d}.')

    def adicionar_series(self):
        L = self.logica
        nomes = [r['serie'] for r in pdb.listar(self.db, 'grupos') if r['ativo']]
        novas = pdb.acrescentar_comentadas(self.db, 'ultimos_vistos', nomes)
        self.recarregar()
        self.msg(f'{len(novas)} serie(s) adicionada(s) como "Nao informado".' if novas else 'Todas as series dos grupos ja estao na lista.')


class AbaAssistidos(_Aba):
    def __init__(self, master, tela):
        super().__init__(master, tela)
        topo = ttk.Frame(self)
        topo.pack(fill='x')
        ttk.Label(topo, text='Buscar serie:').pack(side='left')
        self.var_filtro = tk.StringVar()
        ttk.Entry(topo, textvariable=self.var_filtro, width=28).pack(side='left', padx=6)
        self.var_filtro.trace_add('write', lambda *_: self.recarregar())
        ttk.Button(topo, text='Atualizar', command=self.recarregar).pack(side='left')
        ttk.Button(topo, text='Remover do historico (selecionadas)', command=self.remover).pack(side='left', padx=(18, 0))
        painel = ttk.PanedWindow(self, orient='vertical')
        painel.pack(fill='both', expand=True, pady=6)
        self.arv = _tabela(painel, [('data', 'Quando', 130), ('serie', 'Serie', 220), ('t', 'Temp.', 55), ('e', 'Ep.', 55),
                                    ('arquivo', 'Arquivo', 330), ('destino', 'Destino', 80)], 10, multiplo=True)
        painel.add(self.arv.quadro, weight=3)
        self.resumo = _tabela(painel, [('serie', 'Serie', 300), ('n', 'Episodios assistidos', 150), ('ult', 'Ultimo', 100)], 6)
        painel.add(self.resumo.quadro, weight=2)
        self.linhas = {}

    def recarregar(self):
        db = self.db
        self.arv.delete(*self.arv.get_children())
        self.linhas = {}
        for i, r in enumerate(pdb.listar_assistidas(db, self.var_filtro.get())):
            iid = f'a{i}'
            self.linhas[iid] = r
            try:
                quando = datetime.strptime(r['data'], '%Y-%m-%dT%H:%M:%S').strftime('%d/%m/%Y %H:%M')
            except ValueError:
                quando = r['data']
            self.arv.insert('', 'end', iid=iid, values=(quando, r['serie'], r['temporada'] or '', r['episodio'] or '',
                                                        r['arquivo'] or '', r['destino'] or ''))
        self.resumo.delete(*self.resumo.get_children())
        for i, (serie, n, t, e) in enumerate(pdb.resumo_assistidas(db)):
            self.resumo.insert('', 'end', iid=f'r{i}', values=(serie, n, f'S{t:02d}E{e:02d}'))
        self.msg(f'{len(self.linhas)} registro(s) de arquivos removidos como assistidos.')

    def remover(self):
        ids = [self.linhas[i]['id'] for i in self.arv.selection() if i in self.linhas]
        if not ids:
            self.msg('Selecione registros na lista (Ctrl/Shift para varios).')
            return
        if not messagebox.askyesno('Remover do historico',
                                   f'Remover {len(ids)} registro(s) do historico?\nOs arquivos ja apagados continuam apagados; '
                                   'isso so muda o "ultimo visto" calculado.'):
            return
        pdb.excluir_assistidas(self.db, ids)
        self.recarregar()
        self.msg(f'{len(ids)} registro(s) removido(s) do historico.')


class AbaConfig(_Aba):
    def __init__(self, master, tela):
        super().__init__(master, tela)
        self.var_est = tk.IntVar(value=180)
        self.var_leg = tk.IntVar(value=10)
        self.var_ps = tk.BooleanVar(value=True)
        f = ttk.LabelFrame(self, text='Regras', padding=10)
        f.pack(fill='x')
        ttk.Label(f, text='Segundos sem alteracao para o video ser considerado pronto:').grid(row=0, column=0, sticky='w', pady=3)
        ttk.Spinbox(f, from_=0, to=86400, width=7, textvariable=self.var_est).grid(row=0, column=1, padx=8)
        ttk.Label(f, text='Idem para legendas (.srt etc.):').grid(row=1, column=0, sticky='w', pady=3)
        ttk.Spinbox(f, from_=0, to=86400, width=7, textvariable=self.var_leg).grid(row=1, column=1, padx=8)
        ttk.Checkbutton(f, text='Criar uma pasta por serie dentro do grupo (Jellyfin/Plex)', variable=self.var_ps).grid(
            row=2, column=0, columnspan=2, sticky='w', pady=3)
        ttk.Button(f, text='Salvar configuracao', command=self.salvar).grid(row=3, column=0, sticky='w', pady=(8, 0))

        b = ttk.LabelFrame(self, text='Banco de dados', padding=10)
        b.pack(fill='x', pady=12)
        self.var_info = tk.StringVar()
        ttk.Label(b, textvariable=self.var_info, justify='left', wraplength=880).pack(anchor='w')
        bt = ttk.Frame(b)
        bt.pack(anchor='w', pady=(8, 0))
        ttk.Button(bt, text='Fazer copia do banco', command=self.copiar).pack(side='left')
        ttk.Button(bt, text='Compactar banco', command=self.compactar).pack(side='left', padx=8)
        pc = ttk.Frame(b)
        pc.pack(anchor='w', pady=(8, 0))
        ttk.Button(pc, text='Exportar dados (para levar a outro PC)...', command=self.exportar).pack(side='left')
        ttk.Button(pc, text='Importar dados de outro banco...', command=self.importar).pack(side='left', padx=8)
        ttk.Label(b, text='Importar JUNTA os dados (grupos, ultimos vistos, assistidos...) sem apagar os atuais e guarda '
                          'uma copia antes. Para usar o mesmo banco nos dois PCs, aponte ORGANIZADOR_PASTA do .env para uma pasta '
                          'sincronizada (Meu Drive).', wraplength=880, justify='left').pack(anchor='w', pady=(8, 0))

    def recarregar(self):
        db = self.db
        cfg = pdb.ler_dict(db, 'config')

        def num(chave, padrao):
            try:
                return max(0, int(cfg.get(chave, padrao)))
            except ValueError:
                return padrao
        self.var_est.set(num('segundos_estavel', 180))
        self.var_leg.set(num('segundos_estavel_legenda', 10))
        self.var_ps.set(cfg.get('pasta_por_serie', 'sim').strip().lower() not in ('nao', 'n', '0', 'false', 'falso'))
        i = pdb.info_banco(db)
        linhas = ', '.join(f'{k}: {v}' for k, v in i['linhas'].items())
        self.var_info.set(f"Arquivo: {db}\nTamanho: {i['tamanho'] / 1024:.0f} KB   |   Importado dos arquivos antigos em: "
                          f"{i['migrado_em'] or '-'}\nLinhas -> {linhas}")

    def salvar(self):
        try:
            est, leg = int(self.var_est.get()), int(self.var_leg.get())
        except (tk.TclError, ValueError):
            self.msg('Os segundos precisam ser numeros inteiros.')
            return
        db = self.db
        pdb.gravar_config(db, 'segundos_estavel', max(0, est))
        pdb.gravar_config(db, 'segundos_estavel_legenda', max(0, leg))
        pdb.gravar_config(db, 'pasta_por_serie', 'sim' if self.var_ps.get() else 'nao')
        self.msg('Configuracao salva.')

    def copiar(self):
        db = self.db
        destino = os.path.join(os.path.dirname(db), 'backups', f'padronizar_{datetime.now():%Y%m%d_%H%M%S}.db')
        try:
            pdb.copiar_banco(db, destino)
        except Exception as e:
            messagebox.showerror('Copia do banco', str(e))
            return
        self.msg(f'Copia salva em {destino}')

    def compactar(self):
        try:
            pdb.compactar(self.db)
        except Exception as e:
            messagebox.showerror('Compactar', str(e))
            return
        self.recarregar()
        self.msg('Banco compactado.')

    def exportar(self):
        db = self.db
        destino = filedialog.asksaveasfilename(
            title='Exportar dados', defaultextension='.db', initialfile=f'padronizar_{datetime.now():%Y%m%d}.db',
            initialdir=os.path.dirname(db), filetypes=[('Banco do Padronizar', '*.db'), ('Todos', '*.*')])
        if not destino:
            return
        try:
            pdb.copiar_banco(db, destino)
        except Exception as e:
            messagebox.showerror('Exportar dados', str(e))
            return
        self.msg(f'Dados exportados para {destino}. Leve o arquivo ao outro PC e use "Importar dados".')

    def importar(self):
        db = self.db
        origem = filedialog.askopenfilename(
            title='Importar dados de outro banco', initialdir=os.path.dirname(db),
            filetypes=[('Banco do Padronizar', '*.db'), ('Todos', '*.*')])
        if not origem:
            return
        if not messagebox.askyesno('Importar dados', f'Juntar os dados de\n{origem}\nao banco atual?\n\n'
                                   'Nada do atual e apagado e uma copia do banco atual e guardada antes.'):
            return
        try:
            res = pdb.importar_banco(db, origem)
        except Exception as e:
            messagebox.showerror('Importar dados', str(e))
            return
        novos = ', '.join(f'{k} {v}' for k, v in res.items() if v) or 'nada novo (os dados ja estavam aqui)'
        self.recarregar()
        self.msg(f'Importado: {novos}.')
        self.depois_de_mudar()


def _sim(valor, padrao=False):
    if valor is None:
        return padrao
    return str(valor).strip().lower() in ('sim', 's', '1', 'true', 'verdadeiro')


class AbaAutomacoes(_Aba):
    """Legendas automaticas, Jellyfin e calendario: opcoes (no banco) e situacao das chaves do .env."""

    def __init__(self, master, tela):
        super().__init__(master, tela)
        self.var_leg_auto = tk.BooleanVar(value=False)
        self.var_leg_min = tk.IntVar(value=30)
        self.var_leg_retry = tk.IntVar(value=6)
        self.var_jf_atu = tk.BooleanVar(value=True)
        self.var_jf_baixa = tk.BooleanVar(value=False)
        self.var_cal_h = tk.IntVar(value=12)
        self.var_integ = tk.StringVar()

        a = ttk.LabelFrame(self, text='Automacoes (valem com o monitor da aba Padronizar ligado)', padding=10)
        a.pack(fill='x')
        ttk.Checkbutton(a, text='Baixar legendas automaticamente dos episodios que estao sem legenda', variable=self.var_leg_auto).grid(
            row=0, column=0, columnspan=3, sticky='w', pady=2)
        ttk.Label(a, text='      rodar a cada (minutos):').grid(row=1, column=0, sticky='w')
        ttk.Spinbox(a, from_=5, to=1440, width=6, textvariable=self.var_leg_min).grid(row=1, column=1, padx=8, sticky='w')
        ttk.Label(a, text='      tentar de novo o mesmo episodio so apos (horas):').grid(row=2, column=0, sticky='w')
        ttk.Spinbox(a, from_=0, to=720, width=6, textvariable=self.var_leg_retry).grid(row=2, column=1, padx=8, sticky='w')
        ttk.Checkbutton(a, text='Avisar o Jellyfin para atualizar a biblioteca depois de mover arquivos / baixar legendas',
                        variable=self.var_jf_atu).grid(row=3, column=0, columnspan=3, sticky='w', pady=2)
        ttk.Checkbutton(a, text='Marcar como assistido (Lixeira) o que o Jellyfin ja marcou como visto, sem perguntar',
                        variable=self.var_jf_baixa).grid(row=4, column=0, columnspan=3, sticky='w', pady=2)
        ttk.Label(a, text='Atualizar o calendario de lancamentos a cada (horas):').grid(row=5, column=0, sticky='w', pady=2)
        ttk.Spinbox(a, from_=1, to=720, width=6, textvariable=self.var_cal_h).grid(row=5, column=1, padx=8, sticky='w')
        ttk.Button(a, text='Salvar', command=self.salvar).grid(row=6, column=0, sticky='w', pady=(8, 0))

        i = ttk.LabelFrame(self, text='Integracoes (as chaves ficam no .env, nunca no banco)', padding=10)
        i.pack(fill='x', pady=12)
        ttk.Label(i, textvariable=self.var_integ, justify='left', wraplength=880).pack(anchor='w')
        bi = ttk.Frame(i)
        bi.pack(anchor='w', pady=(8, 0))
        ttk.Button(bi, text='Testar Jellyfin', command=self.testar_jellyfin).pack(side='left')
        ttk.Button(bi, text='Testar TMDB', command=self.testar_tmdb).pack(side='left', padx=8)
        ttk.Button(bi, text='Testar SubDL', command=self.testar_subdl).pack(side='left')

    def recarregar(self):
        cfg = pdb.ler_dict(self.db, 'config')

        def num(chave, padrao):
            try:
                return max(0, int(cfg.get(chave, padrao)))
            except ValueError:
                return padrao
        self.var_leg_auto.set(_sim(cfg.get('legenda_automatica')))
        self.var_leg_min.set(num('legenda_auto_minutos', 30) or 30)
        self.var_leg_retry.set(num('legenda_auto_retry_horas', 6))
        self.var_jf_atu.set(_sim(cfg.get('jellyfin_atualizar'), True))
        self.var_jf_baixa.set(_sim(cfg.get('jellyfin_baixa_automatica')))
        self.var_cal_h.set(num('calendario_horas', 12) or 12)
        envs = self.logica.env_dicts(self.app.pasta)
        chaves = ('TMDB_API_KEY', 'JELLYFIN_URL', 'JELLYFIN_API_KEY', 'JELLYFIN_USUARIO', 'JELLYFIN_USUARIO_ESPOSA',
                  'LEGENDAS_EMAIL', 'LEGENDAS_SENHA', 'SUBDL_API_KEY')
        self.var_integ.set('No .env:   ' + '   |   '.join(f"{k}: {'ok' if ext.pega_env(envs, k) else 'FALTANDO'}" for k in chaves) +
                           '\n\nTMDB_API_KEY = chave gratis do themoviedb.org (Configuracoes > API); serve para o calendario de lancamentos.\n'
                           'JELLYFIN_URL (ex.: http://localhost:8096), JELLYFIN_API_KEY (Painel do Jellyfin > Chaves de API) e JELLYFIN_USUARIO.\n'
                           'SUBDL_API_KEY = chave do subdl.com: segunda fonte de legendas pt-BR (SUBDL_IDIOMAS, opcional, muda o codigo do idioma; padrao BR_PT).\n'
                           'JELLYFIN_USUARIO_ESPOSA e opcional: com ele, em "Eu e Esposa" so conta como visto o que os dois viram.')

    def salvar(self):
        try:
            valores = {'legenda_automatica': 'sim' if self.var_leg_auto.get() else 'nao',
                       'legenda_auto_minutos': max(5, int(self.var_leg_min.get())),
                       'legenda_auto_retry_horas': max(0, int(self.var_leg_retry.get())),
                       'jellyfin_atualizar': 'sim' if self.var_jf_atu.get() else 'nao',
                       'jellyfin_baixa_automatica': 'sim' if self.var_jf_baixa.get() else 'nao',
                       'calendario_horas': max(1, int(self.var_cal_h.get()))}
        except (tk.TclError, ValueError):
            self.msg('Os minutos e as horas precisam ser numeros inteiros.')
            return
        db = self.db
        for k, v in valores.items():
            pdb.gravar_config(db, k, v)
        self.msg('Automacoes salvas.')

    def _em_segundo_plano(self, funcao):
        """Roda `funcao` (devolve um texto) fora da janela e mostra o resultado quando terminar."""
        self.msg('Testando...')
        fila = queue.Queue()

        def tarefa():
            try:
                fila.put(funcao())
            except Exception as e:
                fila.put(f'Falhou: {e}')
        threading.Thread(target=tarefa, daemon=True).start()

        def espera():
            try:
                self.msg(fila.get_nowait())
            except queue.Empty:
                self.after(300, espera)
        self.after(300, espera)

    def testar_jellyfin(self):
        cfg = ext.jellyfin_cfg(self.logica.env_dicts(self.app.pasta))
        if not cfg:
            self.msg('Defina JELLYFIN_URL e JELLYFIN_API_KEY no .env.')
            return
        self._em_segundo_plano(lambda: ext.testar_jellyfin(cfg))

    def testar_subdl(self):
        cfg = ext.subdl_cfg(self.logica.env_dicts(self.app.pasta))
        if not cfg:
            self.msg('Defina SUBDL_API_KEY no .env (chave em subdl.com, na pagina da sua conta > API).')
            return
        self._em_segundo_plano(lambda: ext.testar_subdl(cfg))

    def testar_tmdb(self):
        chave = ext.tmdb_chave(self.logica.env_dicts(self.app.pasta))
        if not chave:
            self.msg('Defina TMDB_API_KEY no .env (chave gratis em themoviedb.org > Configuracoes > API).')
            return
        self._em_segundo_plano(lambda: ext.testar_tmdb(chave))


class AbaAvisos(_Aba):
    """Telegram, resumo semanal, backup automatico, painel/calendario para o celular, Jellyfin (marcar visto), streaming e Trakt.
    As opcoes ficam no banco; chaves e caminhos ficam no .env (veja o texto da tela)."""
    DIAS = ('Segunda', 'Terca', 'Quarta', 'Quinta', 'Sexta', 'Sabado', 'Domingo')
    NOME_TAREFA = 'ControleSeriesAgente'

    def __init__(self, master, tela):
        super().__init__(master, tela)
        B = tk.BooleanVar
        self.v = {'telegram_avisos': B(value=False), 'aviso_pronto': B(value=True), 'aviso_saiu': B(value=True),
                  'aviso_estreia': B(value=True), 'aviso_legenda': B(value=True), 'resumo_semanal': B(value=False),
                  'backup_automatico': B(value=False), 'gerar_painel': B(value=True), 'jellyfin_marcar_visto': B(value=True),
                  'streaming': B(value=True), 'trakt_automatico': B(value=False)}
        self.var_dia = tk.StringVar(value='Domingo')
        self.var_hora = tk.IntVar(value=9)
        self.var_manter = tk.IntVar(value=14)
        self.var_env = tk.StringVar()
        self.var_agente = tk.StringVar()
        self._fila = queue.Queue()
        self.var_status = tk.StringVar()
        ttk.Label(self, textvariable=self.var_status, font=NEGRITO, wraplength=900, justify='left').pack(anchor='w', pady=(0, 6))

        t = ttk.LabelFrame(self, text='Telegram (avisos)', padding=8)
        t.pack(fill='x')
        ttk.Checkbutton(t, text='Enviar avisos pelo Telegram (precisa de TELEGRAM_BOT_TOKEN e TELEGRAM_CHAT_ID no .env)',
                        variable=self.v['telegram_avisos']).grid(row=0, column=0, columnspan=4, sticky='w')
        for i, (k, txt) in enumerate((('aviso_pronto', 'episodio pronto para assistir'), ('aviso_saiu', 'episodio que saiu (ainda nao esta na pasta)'),
                                      ('aviso_estreia', 'estreia hoje ou amanha'), ('aviso_legenda', 'legenda baixada'))):
            ttk.Checkbutton(t, text=txt, variable=self.v[k]).grid(row=1 + i // 2, column=i % 2, sticky='w', padx=(20, 0))
        bt = ttk.Frame(t)
        bt.grid(row=3, column=0, columnspan=4, sticky='w', pady=(6, 0))
        ttk.Button(bt, text='Testar Telegram', command=self.testar_telegram).pack(side='left')
        ttk.Button(bt, text='Descobrir meu chat id', command=self.descobrir_chat).pack(side='left', padx=6)
        ttk.Button(bt, text='Enviar avisos agora', command=lambda: self.rodar({'avisos'}, 'Avisos')).pack(side='left')

        r = ttk.LabelFrame(self, text='Resumo semanal (Telegram e/ou e-mail)', padding=8)
        r.pack(fill='x', pady=(8, 0))
        ttk.Checkbutton(r, text='Enviar o resumo toda semana, no dia', variable=self.v['resumo_semanal']).pack(side='left')
        ttk.Combobox(r, textvariable=self.var_dia, values=self.DIAS, state='readonly', width=9).pack(side='left', padx=4)
        ttk.Label(r, text='a partir das').pack(side='left')
        ttk.Spinbox(r, from_=0, to=23, width=4, textvariable=self.var_hora).pack(side='left', padx=4)
        ttk.Label(r, text='h').pack(side='left')
        ttk.Button(r, text='Testar e-mail', command=self.testar_email).pack(side='left', padx=(14, 0))
        ttk.Button(r, text='Enviar resumo agora', command=self.resumo_agora).pack(side='left', padx=6)

        b = ttk.LabelFrame(self, text='Backup, painel para o celular e calendario de estreias', padding=8)
        b.pack(fill='x', pady=(8, 0))
        ttk.Checkbutton(b, text='Backup automatico do banco (1 por dia) em BACKUP_PASTA; manter as', variable=self.v['backup_automatico']).grid(
            row=0, column=0, sticky='w')
        ttk.Spinbox(b, from_=1, to=365, width=5, textvariable=self.var_manter).grid(row=0, column=1, padx=4)
        ttk.Label(b, text='mais novas').grid(row=0, column=2, sticky='w')
        ttk.Checkbutton(b, text='Manter atualizados o painel.html e o estreias.ics (para abrir no celular / Google Agenda)',
                        variable=self.v['gerar_painel']).grid(row=1, column=0, columnspan=3, sticky='w')
        bb = ttk.Frame(b)
        bb.grid(row=2, column=0, columnspan=3, sticky='w', pady=(6, 0))
        ttk.Button(bb, text='Fazer backup agora', command=self.backup_agora).pack(side='left')
        ttk.Button(bb, text='Gerar painel e calendario agora', command=lambda: self.rodar({'arquivos'}, 'Painel')).pack(side='left', padx=6)

        j = ttk.LabelFrame(self, text='Jellyfin, streaming e Trakt', padding=8)
        j.pack(fill='x', pady=(8, 0))
        ttk.Checkbutton(j, text='Ao marcar "Assistida", marcar tambem como visto no Jellyfin', variable=self.v['jellyfin_marcar_visto']).grid(
            row=0, column=0, columnspan=3, sticky='w')
        ttk.Checkbutton(j, text='Mostrar onde assistir (streaming, via TMDB/JustWatch; pais em TMDB_PAIS, padrao BR)',
                        variable=self.v['streaming']).grid(row=1, column=0, columnspan=3, sticky='w')
        ttk.Checkbutton(j, text='Enviar o que eu assistir para o Trakt (TRAKT_CLIENT_ID e TRAKT_CLIENT_SECRET no .env)',
                        variable=self.v['trakt_automatico']).grid(row=2, column=0, columnspan=3, sticky='w')
        bj = ttk.Frame(j)
        bj.grid(row=3, column=0, columnspan=3, sticky='w', pady=(6, 0))
        ttk.Button(bj, text='Conectar ao Trakt', command=self.conectar_trakt).pack(side='left')
        ttk.Button(bj, text='Enviar historico ao Trakt agora', command=self.enviar_trakt).pack(side='left', padx=6)

        a = ttk.LabelFrame(self, text='Agente em segundo plano (roda mesmo com o programa fechado)', padding=8)
        a.pack(fill='x', pady=(8, 0))
        ttk.Label(a, text='Cria uma tarefa do Windows que, a cada 15 minutos, atualiza calendario/streaming, baixa legendas, manda os avisos, '
                          'o resumo, o backup e o painel. Com a janela do programa aberta, o agente nao faz nada (a janela ja faz).',
                  wraplength=900, justify='left').pack(anchor='w')
        ba = ttk.Frame(a)
        ba.pack(anchor='w', pady=(6, 0))
        ttk.Button(ba, text='Instalar agente', command=self.instalar_agente).pack(side='left')
        ttk.Button(ba, text='Remover agente', command=self.remover_agente).pack(side='left', padx=6)
        ttk.Button(ba, text='Ver log do agente', command=self.ver_log).pack(side='left')
        ttk.Label(a, textvariable=self.var_agente).pack(anchor='w', pady=(4, 0))

        ttk.Button(self, text='Salvar opcoes', command=self.salvar).pack(anchor='w', pady=8)
        ttk.Label(self, textvariable=self.var_env, justify='left', wraplength=900).pack(anchor='w')

    def msg(self, texto):
        """Mostra o resultado aqui no topo da aba (a barra de status da janela fica longe e passava despercebida)."""
        self.var_status.set(texto)
        super().msg(texto)

    # ---- opcoes
    def recarregar(self):
        cfg = pdb.ler_dict(self.db, 'config')
        padroes = {'aviso_pronto': True, 'aviso_saiu': True, 'aviso_estreia': True, 'aviso_legenda': True, 'gerar_painel': True,
                   'jellyfin_marcar_visto': True, 'streaming': True}
        for k, var in self.v.items():
            var.set(av._sim(cfg.get(k), padroes.get(k, False)))
        self.var_dia.set(self.DIAS[min(6, max(0, av._num(cfg.get('resumo_dia'), 6)))])
        self.var_hora.set(av._num(cfg.get('resumo_hora'), 9))
        self.var_manter.set(av._num(cfg.get('backup_manter'), 14))
        envs = self.logica.env_dicts(self.app.pasta)
        chaves = ('TELEGRAM_BOT_TOKEN', 'TELEGRAM_CHAT_ID', 'EMAIL_SMTP_HOST', 'EMAIL_DESTINO', 'BACKUP_PASTA', 'TRAKT_CLIENT_ID',
                  'TRAKT_CLIENT_SECRET', 'TMDB_API_KEY')
        self.var_env.set('No .env:   ' + '   |   '.join(f"{k}: {'ok' if ext.pega_env(envs, k) else 'FALTANDO'}" for k in chaves) +
                         '\n\nTELEGRAM_BOT_TOKEN: crie o bot no Telegram com @BotFather (/newbot). Mande /start para o bot e use "Descobrir meu chat id". '
                         'TELEGRAM_CHAT_ID aceita mais de um id (separados por virgula).\n'
                         'E-mail (resumo): EMAIL_SMTP_HOST, EMAIL_SMTP_PORT, EMAIL_USUARIO, EMAIL_SENHA, EMAIL_REMETENTE, EMAIL_DESTINO.   '
                         'BACKUP_PASTA (ex.: pasta do Meu Drive); PAINEL_HTML e CALENDARIO_ICS (opcionais; padrao dentro de BACKUP_PASTA).\n'
                         'Trakt: crie um app em trakt.tv/oauth/applications/new (Redirect uri: urn:ietf:wg:oauth:2.0:oob).')
        self._situacao_agente()

    def salvar(self):
        try:
            hora, manter = int(self.var_hora.get()), int(self.var_manter.get())
        except (tk.TclError, ValueError):
            self.msg('Hora e quantidade de backups precisam ser numeros inteiros.')
            return
        db = self.db
        for k, var in self.v.items():
            pdb.gravar_config(db, k, 'sim' if var.get() else 'nao')
        pdb.gravar_config(db, 'resumo_dia', self.DIAS.index(self.var_dia.get()) if self.var_dia.get() in self.DIAS else 6)
        pdb.gravar_config(db, 'resumo_hora', min(23, max(0, hora)))
        pdb.gravar_config(db, 'backup_manter', max(1, manter))
        self.msg('Opcoes salvas.')

    # ---- execucao fora da janela
    def _em_segundo_plano(self, funcao, inicio='Executando...'):
        self.msg(inicio)
        fila = queue.Queue()

        def tarefa():
            try:
                fila.put(funcao())
            except Exception as e:
                fila.put(f'Falhou: {e}')
        threading.Thread(target=tarefa, daemon=True).start()

        def espera():
            try:
                texto = fila.get_nowait()
            except queue.Empty:
                self.after(300, espera)
                return
            m = re.search(r'TELEGRAM_CHAT_ID=[-\d,]+', texto)
            if m:                                               # ja deixa copiado: e so colar no .env
                self.clipboard_clear()
                self.clipboard_append(m.group(0))
                texto += f'\n\nCOPIADO: {m.group(0)}\nAbra o .env, cole essa linha (Ctrl+V) e salve.'
            self.msg(texto)
            messagebox.showinfo('Avisos', texto, parent=self)
        self.after(300, espera)

    def _envs(self):
        return self.logica.env_dicts(self.app.pasta)

    def testar_telegram(self):
        tg = av.telegram_cfg(self._envs())
        if not tg:
            self.msg('Defina TELEGRAM_BOT_TOKEN e TELEGRAM_CHAT_ID no .env.')
            return
        self._em_segundo_plano(lambda: av.telegram_testar(tg), 'Enviando teste...')

    def descobrir_chat(self):
        token = ext.pega_env(self._envs(), 'TELEGRAM_BOT_TOKEN')
        if not token:
            self.msg('Defina TELEGRAM_BOT_TOKEN no .env (token do @BotFather) e mande /start para o seu bot.')
            return

        def f():
            achados = av.telegram_descobrir_chats(token)
            if not achados:
                return 'Nenhuma conversa ainda: abra o seu bot no Telegram, mande /start e clique de novo.'
            return 'Coloque no .env:  TELEGRAM_CHAT_ID=' + ','.join(i for i, _n in achados) + '   (' + '; '.join(f'{n} = {i}' for i, n in achados) + ')'
        self._em_segundo_plano(f, 'Procurando...')

    def testar_email(self):
        em = av.email_cfg(self._envs())
        if not em:
            self.msg('Defina EMAIL_SMTP_HOST e EMAIL_DESTINO (e usuario/senha) no .env.')
            return
        self._em_segundo_plano(lambda: av.email_testar(em), 'Enviando e-mail de teste...')

    def rodar(self, so, nome):
        pasta, envs = self.app.pasta, self._envs()
        self.salvar()
        self._em_segundo_plano(lambda: ' '.join(av.rotinas(self.logica, pasta, envs, so=so)) or f'{nome}: nada a fazer agora.',
                               f'{nome}...')

    def resumo_agora(self):
        pasta, envs = self.app.pasta, self._envs()

        def f():
            db, _eps, linhas = av.levantar(self.logica, pasta)
            return av.enviar_resumo(db, envs, linhas)
        self._em_segundo_plano(f, 'Enviando resumo...')

    def backup_agora(self):
        destino = ext.pega_env(self._envs(), 'BACKUP_PASTA')
        if not destino:
            self.msg('Defina BACKUP_PASTA no .env (ex.: uma pasta do Meu Drive).')
            return
        db, manter = self.db, max(1, av._num(self.var_manter.get(), 14))
        self._em_segundo_plano(lambda: f'Backup gravado: {av.backup_automatico(db, destino, manter, forcar=True)}', 'Copiando o banco...')

    # ---- Trakt
    def _trakt(self):
        if trk is None:
            self.msg('Modulo do Trakt ausente.')
            return None
        tc = trk.trakt_cfg(self._envs())
        if not tc:
            self.msg('Defina TRAKT_CLIENT_ID e TRAKT_CLIENT_SECRET no .env (app em trakt.tv/oauth/applications/new).')
        return tc

    def conectar_trakt(self):
        tc = self._trakt()
        if not tc:
            return
        arq = trk.caminho_token(self.logica.dir_cfg(self.app.pasta))
        self.msg('Pedindo o codigo ao Trakt...')

        def tarefa():
            try:
                dados = trk.iniciar_dispositivo(tc)
                self._fila.put(('codigo', dados))
                trk.gravar_tokens(arq, trk.aguardar_dispositivo(tc, dados))
                self._fila.put(('fim', 'Trakt conectado. Use "Enviar historico ao Trakt agora".'))
            except Exception as e:
                self._fila.put(('fim', f'Trakt: {e}'))
        threading.Thread(target=tarefa, daemon=True).start()
        self.after(300, self._esperar_trakt)

    def _esperar_trakt(self):
        try:
            while True:
                tipo, dado = self._fila.get_nowait()
                if tipo == 'codigo':
                    import webbrowser
                    self.clipboard_clear()
                    self.clipboard_append(dado['user_code'])
                    webbrowser.open(dado['verification_url'])
                    self.msg(f"Trakt: digite o codigo {dado['user_code']} em {dado['verification_url']} (copiado; a pagina abriu). Aguardando voce autorizar...")
                else:
                    self.msg(dado)
                    return
        except queue.Empty:
            pass
        self.after(400, self._esperar_trakt)

    def enviar_trakt(self):
        tc = self._trakt()
        if not tc:
            return
        db, pasta_cfg = self.db, self.logica.dir_cfg(self.app.pasta)
        self._em_segundo_plano(lambda: trk.enviar_pendentes(db, tc, pasta_cfg, pdb.ler_estado(db), pdb.ler_calendario(db)),
                               'Enviando ao Trakt...')

    # ---- agente (tarefa agendada do Windows)
    def _comando_agente(self):
        import sys
        if getattr(sys, 'frozen', False):
            return f'"{sys.executable}" --agente'
        pyw = os.path.join(os.path.dirname(sys.executable), 'pythonw.exe')
        return f'"{pyw if os.path.exists(pyw) else sys.executable}" "{os.path.abspath(sys.argv[0])}" --agente'

    def _schtasks(self, *args):
        import subprocess
        import sys
        if sys.platform != 'win32':
            return None, 'So no Windows.'
        r = subprocess.run(['schtasks', *args], capture_output=True, text=True, creationflags=0x08000000)
        return r.returncode == 0, (r.stdout + r.stderr).strip()

    def _situacao_agente(self):
        ok, _t = self._schtasks('/Query', '/TN', self.NOME_TAREFA)
        self.var_agente.set('Agente: INSTALADO (tarefa "' + self.NOME_TAREFA + '").' if ok else 'Agente: nao instalado.')

    def instalar_agente(self):
        ok, txt = self._schtasks('/Create', '/TN', self.NOME_TAREFA, '/SC', 'MINUTE', '/MO', '15', '/TR', self._comando_agente(), '/F')
        self.msg('Agente instalado: roda a cada 15 minutos enquanto voce estiver logado.' if ok else f'Nao foi possivel instalar: {txt}')
        self._situacao_agente()

    def remover_agente(self):
        ok, txt = self._schtasks('/Delete', '/TN', self.NOME_TAREFA, '/F')
        self.msg('Agente removido.' if ok else f'Nao foi possivel remover: {txt}')
        self._situacao_agente()

    def ver_log(self):
        arq = os.path.join(self.logica.dir_cfg(self.app.pasta), 'agente.log')
        if not os.path.exists(arq):
            self.msg('O agente ainda nao gravou nenhum log.')
            return
        try:
            os.startfile(arq)
        except (AttributeError, OSError) as e:
            self.msg(f'Nao foi possivel abrir {arq}: {e}')


class AbaBackups(_Aba):
    def __init__(self, master, tela):
        super().__init__(master, tela)
        ttk.Label(self, text='Cada vez que grupos, excecoes ou ultimos vistos sao alterados, o texto anterior fica guardado aqui.',
                  wraplength=900).pack(anchor='w')
        self.arv = _tabela(self, [('id', 'N.', 60), ('data', 'Quando', 170), ('tabela', 'Tabela', 160), ('tam', 'Tamanho (bytes)', 130)], 12)
        self.arv.quadro.pack(fill='both', expand=True, pady=6)
        f = ttk.Frame(self)
        f.pack(fill='x')
        ttk.Button(f, text='Ver texto', command=self.ver).pack(side='left')
        ttk.Button(f, text='Restaurar este backup', command=self.restaurar).pack(side='left', padx=8)
        self.linhas = {}

    def recarregar(self):
        self.arv.delete(*self.arv.get_children())
        self.linhas = {}
        for i, r in enumerate(pdb.listar_backups(self.db)):
            iid = f'b{i}'
            self.linhas[iid] = r
            self.arv.insert('', 'end', iid=iid, values=(r['id'], r['data'].replace('T', ' '), r['tabela'], r['tamanho']))

    def _selecionado(self):
        sel = self.arv.selection()
        if not sel or sel[0] not in self.linhas:
            self.msg('Selecione um backup na lista.')
            return None
        return self.linhas[sel[0]]

    def ver(self):
        r = self._selecionado()
        if not r:
            return
        jan = tk.Toplevel(self)
        jan.title(f"Backup {r['id']} - {r['tabela']} - {r['data']}")
        jan.geometry('560x420')
        caixa = tk.Text(jan, wrap='none', font=('Consolas', 10))
        caixa.insert('1.0', pdb.texto_backup(self.db, r['id']))
        caixa.configure(state='disabled')
        caixa.pack(fill='both', expand=True, padx=8, pady=8)

    def restaurar(self):
        r = self._selecionado()
        if not r:
            return
        if not messagebox.askyesno('Restaurar', f"Voltar a tabela {r['tabela']} ao conteudo de {r['data'].replace('T', ' ')}?\n"
                                                'O conteudo atual tambem fica guardado como backup.'):
            return
        try:
            tabela = pdb.restaurar_backup(self.db, r['id'])
        except ValueError as e:
            self.msg(str(e))
            return
        self.recarregar()
        self.msg(f'Tabela {tabela} restaurada.')
        self.depois_de_mudar()


class Manutencao(ttk.Frame):
    """Aba 'Manutencao' do programa."""
    def __init__(self, master, app, logica):
        super().__init__(master)
        self.app = app
        self.logica = logica
        self.var_msg = tk.StringVar()
        self.nb = ttk.Notebook(self)
        self.nb.pack(fill='both', expand=True, padx=8, pady=(8, 0))
        self.abas = []
        for classe, titulo in ((AbaGrupos, 'Series e grupos'), (AbaPadraoNome, 'Padrao de nome'),
                               (AbaUltimos, 'Ultimos vistos'), (AbaAssistidos, 'Assistidos'),
                               (AbaConfig, 'Configuracao'), (AbaAutomacoes, 'Automacoes'), (AbaAvisos, 'Avisos'),
                               (AbaBackups, 'Backups')):
            aba = classe(self.nb, self)
            self.nb.add(aba, text=titulo)
            self.abas.append(aba)
        ttk.Label(self, textvariable=self.var_msg, anchor='w', padding=(10, 4)).pack(fill='x')
        self.nb.bind('<<NotebookTabChanged>>', lambda e: self.recarregar())

    def recarregar(self):
        try:
            atual = self.abas[self.nb.index(self.nb.select())]
            atual.recarregar()
        except Exception as e:
            self.var_msg.set(f'Erro ao ler o banco: {e}')
