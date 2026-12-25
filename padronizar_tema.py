"""Visual do Controle de series (tema claro). So aparencia: nenhuma funcao muda aqui.
Pensado para daltonismo: a selecao usa forma e peso (negrito, marca, borda) alem do azul."""
import tkinter as tk
import tkinter.font as tkfont
from tkinter import ttk

FUNDO = '#f3f5f8'          # fundo da janela
BRANCO = '#ffffff'         # cartoes, tabelas e campos
BORDA = '#cfd6e0'
TEXTO = '#1f2937'
APAGADO = '#6b7280'
AZUL = '#1d4ed8'           # destaque (mesmo azul de padronizar_cores)
AZUL_CLARO = '#dbe6fd'
PASSAR = '#e8edf5'         # mouse por cima

_IMAGENS = []              # o Tk apaga a imagem se o Python soltar a referencia


def _marca(root, redonda, ligada, tam=16):
    """Desenha a caixa de marcar/opcao: ligada = azul cheio com sinal branco (muda a forma, nao so a cor)."""
    img = tk.PhotoImage(master=root, width=tam + 6, height=tam)
    meio = (tam - 1) / 2
    for y in range(tam):
        for x in range(tam):
            d = ((x - meio) ** 2 + (y - meio) ** 2) ** 0.5
            if redonda:
                if d > tam / 2:
                    continue
                cor = (AZUL if ligada else APAGADO) if d > tam / 2 - 2 else (BRANCO if not ligada or d > 3 else AZUL)
                if ligada and d <= 3.5:
                    cor = AZUL
            else:
                borda = x in (0, 1, tam - 2, tam - 1) or y in (0, 1, tam - 2, tam - 1)
                cor = AZUL if ligada else (APAGADO if borda else BRANCO)
            img.put(cor, (x, y))
    if ligada and not redonda:                       # sinal de "visto" branco
        for x, y in ((3, 8), (4, 9), (5, 10), (6, 11), (7, 10), (8, 9), (9, 8), (10, 7), (11, 6), (12, 5)):
            img.put(BRANCO, (x, y - 1, x + 1, y + 1))
    _IMAGENS.append(img)
    return img


def _fontes(root):
    familia = 'Segoe UI' if 'Segoe UI' in tkfont.families(root) else None
    for nome in ('TkDefaultFont', 'TkTextFont', 'TkMenuFont', 'TkHeadingFont'):
        f = tkfont.nametofont(nome, root=root)
        f.configure(size=10, **({'family': familia} if familia else {}))


def aplicar(root):
    """Chamar uma vez, antes de criar os widgets."""
    s = ttk.Style(root)
    s.theme_use('clam')
    _fontes(root)
    root.configure(background=FUNDO)
    for opcao, valor in (('*Toplevel.background', FUNDO), ('*Canvas.background', FUNDO), ('*Listbox.background', BRANCO),
                         ('*Listbox.foreground', TEXTO), ('*Listbox.selectBackground', AZUL), ('*Listbox.selectForeground', BRANCO),
                         ('*Listbox.relief', 'flat'), ('*Listbox.highlightThickness', 1), ('*Listbox.highlightBackground', BORDA),
                         ('*Text.background', BRANCO), ('*Text.relief', 'flat'), ('*Text.highlightThickness', 1),
                         ('*Text.highlightBackground', BORDA), ('*TCombobox*Listbox.selectBackground', AZUL)):
        root.option_add(opcao, valor)

    s.configure('.', background=FUNDO, foreground=TEXTO, bordercolor=BORDA, lightcolor=BORDA, darkcolor=BORDA,
                troughcolor=FUNDO, focuscolor=AZUL, selectbackground=AZUL, selectforeground=BRANCO, insertcolor=TEXTO)
    s.map('.', foreground=[('disabled', APAGADO)])

    s.configure('TButton', background=BRANCO, padding=(12, 5), relief='solid', borderwidth=1, anchor='center')
    s.map('TButton', background=[('pressed', AZUL_CLARO), ('active', PASSAR), ('disabled', FUNDO)],
          bordercolor=[('focus', AZUL), ('active', AZUL)], lightcolor=[('pressed', AZUL_CLARO), ('active', PASSAR)],
          darkcolor=[('pressed', AZUL_CLARO), ('active', PASSAR)])

    # botao principal (Aplicar, Salvar): cheio e em negrito, se destaca sem depender so da cor
    s.configure('Destaque.TButton', background=AZUL, foreground=BRANCO, bordercolor=AZUL, lightcolor=AZUL, darkcolor=AZUL)
    s.map('Destaque.TButton', background=[('disabled', FUNDO), ('pressed', '#163a9e'), ('active', '#2a5be6')],
          foreground=[('disabled', APAGADO)], bordercolor=[('disabled', BORDA)],
          lightcolor=[('disabled', FUNDO), ('active', '#2a5be6')], darkcolor=[('disabled', FUNDO), ('active', '#2a5be6')])

    for campo in ('TEntry', 'TCombobox', 'TSpinbox'):
        s.configure(campo, fieldbackground=BRANCO, padding=4, arrowsize=13)
        s.map(campo, bordercolor=[('focus', AZUL)], lightcolor=[('focus', AZUL)],
              fieldbackground=[('disabled', FUNDO), ('readonly', BRANCO)])
    s.map('TCombobox', selectbackground=[('readonly', BRANCO)], selectforeground=[('readonly', TEXTO)])

    # abas: a escolhida fica branca, em negrito e com a faixa azul em cima
    s.configure('TNotebook', background=FUNDO, borderwidth=0, tabmargins=(8, 6, 8, 0))
    s.configure('TNotebook.Tab', padding=(14, 6), background=FUNDO, foreground=APAGADO, borderwidth=1)
    negrito = tkfont.nametofont('TkDefaultFont', root=root).copy()
    negrito.configure(weight='bold')
    _IMAGENS.append(negrito)
    s.map('TNotebook.Tab', background=[('selected', BRANCO), ('active', PASSAR)], foreground=[('selected', AZUL), ('active', TEXTO)],
          font=[('selected', negrito)], lightcolor=[('selected', AZUL)], bordercolor=[('selected', AZUL)],
          padding=[('selected', (14, 6))], expand=[('selected', (0, 2, 0, 0))])

    s.configure('Treeview', background=BRANCO, fieldbackground=BRANCO, rowheight=28, borderwidth=1)
    s.map('Treeview', background=[('selected', AZUL)], foreground=[('selected', BRANCO)])
    s.configure('Treeview.Heading', background=PASSAR, foreground=TEXTO, relief='flat', padding=(6, 6), font=negrito)
    s.map('Treeview.Heading', background=[('active', AZUL_CLARO)])

    s.configure('TLabelframe', borderwidth=1, relief='solid')
    s.configure('TLabelframe.Label', foreground=AZUL, font=negrito)

    for o, dirs in (('Vertical', 'ns'), ('Horizontal', 'ew')):        # barras finas, sem setas
        nome = f'{o}.TScrollbar'
        s.layout(nome, [(f'{o}.Scrollbar.trough', {'sticky': dirs, 'children': [
            (f'{o}.Scrollbar.thumb', {'expand': '1', 'sticky': 'nswe'})]})])
        s.configure(nome, background='#b8c1ce', troughcolor=FUNDO, bordercolor=FUNDO, lightcolor='#b8c1ce',
                    darkcolor='#b8c1ce', gripcount=0, width=11, arrowsize=11)
        s.map(nome, background=[('active', APAGADO)])

    for tipo, redonda in (('Checkbutton', False), ('Radiobutton', True)):
        elem = f'PJ.{tipo}.indicator'
        if elem not in s.element_names():
            s.element_create(elem, 'image', _marca(root, redonda, False), ('selected', _marca(root, redonda, True)), sticky='w')
        s.layout(f'T{tipo}', [(f'{tipo}.padding', {'sticky': 'nswe', 'children': [
            (elem, {'side': 'left', 'sticky': ''}),
            (f'{tipo}.focus', {'side': 'left', 'sticky': '', 'children': [(f'{tipo}.label', {'sticky': 'nswe'})]})]})])
        s.configure(f'T{tipo}', padding=3)
        s.map(f'T{tipo}', background=[('active', FUNDO)])
