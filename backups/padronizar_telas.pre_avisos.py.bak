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

import padronizar_db as pdb
import padronizar_extras as ext
from padronizar_cores import LARANJA, NEGRITO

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
                               (AbaConfig, 'Configuracao'), (AbaAutomacoes, 'Automacoes'), (AbaBackups, 'Backups')):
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
