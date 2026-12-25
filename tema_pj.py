# -*- coding: utf-8 -*-
"""Tema unico das GUIs do PJ: claro/escuro, seguro para daltonismo (azul/laranja, sem vermelho x verde).

Uso:   tema_pj.aplicar(root)              # logo apos criar a janela
       tema_pj.alternar(root)             # botao claro/escuro (a escolha vale para todas as telas)
       @tema_pj.pintado                   # em cima do metodo que desenha num Canvas
"""
import colorsys
import functools
import json
import os
import tkinter as tk
from tkinter import ttk

PALETAS = {
    "claro": {"fundo": "#f4f6f8", "painel": "#ffffff", "campo": "#ffffff", "texto": "#14181f", "suave": "#515a66",
              "borda": "#c3cad3", "destaque": "#005a9c", "sobre": "#ffffff", "botao": "#e6eaf0", "realce": "#d6e6f5",
              "lateral": "#e8ecf1"},
    "escuro": {"fundo": "#1b1f26", "painel": "#242a33", "campo": "#12161c", "texto": "#eef1f5", "suave": "#aab4c0",
               "borda": "#434c59", "destaque": "#56b4e9", "sobre": "#08121c", "botao": "#323a46", "realce": "#2b4258",
               "lateral": "#151920"},
}
FONTE = "Segoe UI"
TAGS = ("OFF", "off", "DIF", "SOBRA", "FALTA", "IGN", "com")      # tags de tabela com cor propria

_modo = None


def _arquivo():
    base = os.environ.get("LOCALAPPDATA") or os.path.expanduser("~")
    return os.path.join(base, "PJ", "tema.json")


def modo():
    global _modo
    if _modo is None:
        _modo = "claro"
        try:
            with open(_arquivo(), encoding="utf-8") as fh:
                if json.load(fh).get("modo") == "escuro":
                    _modo = "escuro"
        except (OSError, ValueError, AttributeError):
            pass
    return _modo


def cores():
    return PALETAS[modo()]


# ---------- traducao de cores fixas (escritas para o tema claro) ----------

def _hex(w, cor):
    r, g, b = (v // 256 for v in w.winfo_rgb(cor))
    return "#%02x%02x%02x" % (r, g, b)


def _rgb(cor):
    return tuple(int(cor[i:i + 2], 16) / 255.0 for i in (1, 3, 5))


def _mistura(a, b, p):
    return "#%02x%02x%02x" % tuple(int(round((x * (1 - p) + y * p) * 255)) for x, y in zip(_rgb(a), _rgb(b)))


def traduzir(w, cor, papel):
    """papel: 'fundo', 'texto' ou 'linha'. No tema claro devolve a propria cor."""
    if not cor:
        return cor
    c = _hex(w, cor)
    atual = cores()
    outra = PALETAS["claro" if modo() == "escuro" else "escuro"]
    for k in ("fundo", "painel", "campo"):            # cor herdada do outro tema
        if papel == "fundo" and c == outra[k] and outra[k] != "#ffffff":
            return atual[k]
    if modo() == "claro":
        return c
    luz, sat = colorsys.rgb_to_hls(*_rgb(c))[1:]
    if papel == "linha":
        return atual["borda"] if luz > 0.45 else atual["suave"]
    if papel == "fundo":
        if luz < 0.75:
            return c
        cinza = max(_rgb(c)) - min(_rgb(c)) < 0.06
        if cinza:
            return atual["painel"] if luz > 0.97 else atual["botao"]
        return _mistura(c, atual["painel"], 0.68)     # aviso colorido: mesmo matiz, escuro
    if luz > 0.75:
        return c                                      # texto claro sobre barra colorida
    if sat < 0.25:
        return atual["texto"] if luz < 0.3 else atual["suave"]
    return _mistura(c, "#ffffff", 0.35) if luz < 0.5 else c


def pintar_canvas(cv):
    for item in cv.find_all():
        tipo = cv.type(item)
        if tipo == "window":
            continue
        for opcao in ("fill", "outline") if tipo not in ("text", "line") else ("fill",):
            try:
                cor = cv.itemcget(item, opcao)
                if cor:
                    cv.itemconfigure(item, **{opcao: traduzir(cv, cor, {"text": "texto", "line": "linha"}.get(tipo, "fundo"))})
            except tk.TclError:
                pass


def pintado(desenhar):
    @functools.wraps(desenhar)
    def envolto(self, *a, **k):
        r = desenhar(self, *a, **k)
        pintar_canvas(self)
        return r
    return envolto


def _original(w, chave, ler):
    guardado = w.__dict__.setdefault("_pj_orig", {})
    if chave not in guardado:
        guardado[chave] = str(ler())
    return guardado[chave]


def pintar(w):
    """Ajusta um widget que o estilo ttk nao alcanca (tk.*, cores fixas, tags de tabela)."""
    if not isinstance(w, tk.Misc):
        return
    try:
        classe = w.winfo_class()
        c = cores()
        if isinstance(w, ttk.Widget):
            if "foreground" in w.keys():
                o = _original(w, "foreground", lambda: w.cget("foreground"))
                if o:
                    w.configure(foreground=traduzir(w, o, "texto"))
            if isinstance(w, ttk.Treeview):
                try:
                    nomes = w.tk.splitlist(w.tk.call(w._w, "tag", "names"))
                except tk.TclError:
                    nomes = TAGS
                for tag in set(TAGS) | {str(n) for n in nomes}:
                    for opcao, papel in (("background", "fundo"), ("foreground", "texto")):
                        o = _original(w, tag + opcao, lambda: w.tag_configure(tag, opcao))
                        if o:
                            w.tag_configure(tag, **{opcao: traduzir(w, o, papel)})
        elif classe in ("Label", "Button", "Checkbutton", "Radiobutton", "Entry", "Labelframe", "Spinbox", "Message"):
            _comum(w, classe)
        elif classe in ("Text", "Listbox"):
            w.configure(background=c["campo"], foreground=c["texto"], highlightbackground=c["borda"],
                        highlightcolor=c["destaque"], selectbackground=c["destaque"], selectforeground=c["sobre"])
            if classe == "Text":
                w.configure(insertbackground=c["texto"])
                for tag in w.tag_names():
                    if tag == "sel":
                        continue
                    for opcao, papel in (("background", "fundo"), ("foreground", "texto")):
                        o = _original(w, "t" + tag + opcao, lambda: w.tag_cget(tag, opcao))
                        if o:
                            w.tag_configure(tag, **{opcao: traduzir(w, o, papel)})
        elif classe in ("Tk", "Toplevel"):
            w.configure(background=c["fundo"])
        elif classe in ("Canvas", "Frame"):
            o = _original(w, "background", lambda: w.cget("background"))
            w.configure(background=c["fundo"] if _neutro(w, o) else o if o.lower() == "#fff1b8" else traduzir(w, o, "fundo"))  # #fff1b8 = cartao de streaming
            if classe == "Canvas":
                borda = _original(w, "highlightbackground", lambda: w.cget("highlightbackground"))
                w.configure(highlightbackground=traduzir(w, borda, "linha"))
    except tk.TclError:
        pass


def _neutro(w, cor):
    """Branco ou cinza bem claro: e fundo comum, nao uma cor com significado."""
    r, g, b = _rgb(_hex(w, cor))
    return max(r, g, b) - min(r, g, b) < 0.04 and min(r, g, b) > 0.93


def _comum(w, classe):
    """Label/Button/Entry... do tkinter: cor padrao segue o tema; fundo claro de aviso fica, com letra escura."""
    c = cores()
    guardado = w.__dict__.setdefault("_pj_comum", {})

    def origem(opcao):
        info = w.configure(opcao)
        atual, padrao = str(w.cget(opcao)), str(info[3])
        if opcao not in guardado or atual != guardado[opcao][1]:      # 1a vez, ou o programa trocou a cor
            guardado[opcao] = [None if atual == padrao else atual, atual]
        return guardado[opcao][0]

    def poe(opcao, cor):
        w.configure(**{opcao: cor})
        guardado[opcao][1] = str(w.cget(opcao))

    bg, fg = origem("background"), origem("foreground")
    base = c["botao"] if classe == "Button" else c["campo"] if classe in ("Entry", "Spinbox") else c["fundo"]
    neutro = bg is not None and _neutro(w, bg)
    if bg is None or neutro:
        poe("background", base)
        poe("foreground", c["texto"] if fg is None else traduzir(w, fg, "texto"))
    else:
        poe("background", bg)                                         # cor com significado: mantem
        claro = colorsys.rgb_to_hls(*_rgb(_hex(w, bg)))[1] > 0.6
        poe("foreground", fg if fg is not None else ("#000000" if claro else "#ffffff"))
    if classe in ("Checkbutton", "Radiobutton"):
        w.configure(selectcolor=c["campo"], activebackground=c["realce"], activeforeground=c["texto"])
    if classe == "Button":
        w.configure(activebackground=c["realce"], activeforeground=c["texto"])
    if classe in ("Entry", "Spinbox"):
        w.configure(insertbackground=c["texto"])


def instalar(root):
    """Para telas simples: aplica o tema e poe o botao claro/escuro numa barrinha no rodape."""
    aplicar(root)
    barra = ttk.Frame(root, padding=(8, 2))
    botao = ttk.Button(barra)

    def rotulo():
        botao.configure(text="◐  Tema claro" if modo() == "escuro" else "◐  Tema escuro")

    botao.configure(command=lambda: (alternar(root), rotulo()))
    rotulo()
    botao.pack(side="right")
    if root.grid_slaves():
        colunas, linhas = root.grid_size()
        barra.grid(row=linhas, column=0, columnspan=max(1, colunas), sticky="ew")
    else:
        irmaos = root.pack_slaves()
        barra.pack(side="bottom", fill="x", **({"before": irmaos[0]} if irmaos else {}))

    def crescer():                                    # abre espaco para a barrinha sem passar da tela
        extra = barra.winfo_reqheight()
        alt, larg = root.winfo_height(), root.winfo_width()
        if alt > 100 and root.state() == "normal" and alt + extra < root.winfo_screenheight() - 80:
            root.geometry(f"{larg}x{alt + extra}")

    root.after(150, crescer)


def _estilos(root):
    c = cores()
    e = ttk.Style(root)
    e.theme_use("clam")
    e.configure(".", background=c["fundo"], foreground=c["texto"], fieldbackground=c["campo"], bordercolor=c["borda"],
                lightcolor=c["fundo"], darkcolor=c["fundo"], troughcolor=c["painel"], focuscolor=c["destaque"],
                selectbackground=c["destaque"], selectforeground=c["sobre"], insertcolor=c["texto"], font=(FONTE, 9))
    for nome in ("TFrame", "TLabel", "TLabelframe", "TCheckbutton", "TRadiobutton"):
        e.configure(nome, background=c["fundo"])                 # vale mais que a cor posta pela propria tela
    e.map(".", foreground=[("disabled", c["suave"])])
    e.configure("Titulo.TLabel", font=(FONTE, 13, "bold"), foreground=c["texto"])
    e.configure("TLabelframe", bordercolor=c["borda"], relief="solid", borderwidth=1)
    e.configure("TLabelframe.Label", font=(FONTE, 9, "bold"), foreground=c["destaque"])
    for nome, fundo, texto, fonte in (("TButton", c["botao"], c["texto"], (FONTE, 9)),
                                      ("Destaque.TButton", c["destaque"], c["sobre"], (FONTE, 10, "bold"))):
        e.configure(nome, background=fundo, foreground=texto, font=fonte, padding=(7, 4), borderwidth=1, justify="center", anchor="center",
                    lightcolor=fundo, darkcolor=fundo)
        e.map(nome, background=[("disabled", c["painel"]), ("pressed", c["realce"]), ("active", c["realce"])],
              foreground=[("disabled", c["suave"]), ("active", c["texto"])])
    for nome in ("TEntry", "TCombobox", "TSpinbox"):
        e.configure(nome, fieldbackground=c["campo"], foreground=c["texto"], padding=3, arrowcolor=c["texto"],
                    background=c["botao"])
        e.map(nome, bordercolor=[("focus", c["destaque"])], fieldbackground=[("readonly", c["campo"]), ("disabled", c["painel"])],
              foreground=[("readonly", c["texto"]), ("disabled", c["suave"])])
    for nome in ("TCheckbutton", "TRadiobutton"):
        e.configure(nome, background=c["fundo"], indicatorbackground=c["campo"], indicatorforeground=c["destaque"])
        e.map(nome, background=[("active", c["realce"])])
    e.configure("TNotebook", background=c["fundo"], borderwidth=0, tabmargins=(0, 2, 0, 0))
    e.configure("TNotebook.Tab", background=c["botao"], foreground=c["texto"], padding=(9, 5), lightcolor=c["botao"])
    e.map("TNotebook.Tab", background=[("selected", c["destaque"]), ("active", c["realce"])],
          foreground=[("selected", c["sobre"])], lightcolor=[("selected", c["destaque"])], padding=[("selected", (9, 5))])
    e.layout("SemAbas.TNotebook.Tab", [])
    e.configure("SemAbas.TNotebook", background=c["fundo"], borderwidth=0, tabmargins=0)
    e.configure("Treeview", background=c["campo"], fieldbackground=c["campo"], foreground=c["texto"], rowheight=24,
                borderwidth=1)
    e.map("Treeview", background=[("selected", c["destaque"])], foreground=[("selected", c["sobre"])])
    e.configure("Treeview.Heading", background=c["botao"], foreground=c["texto"], font=(FONTE, 9, "bold"), padding=(6, 4))
    e.map("Treeview.Heading", background=[("active", c["realce"])])
    for nome in ("Vertical.TScrollbar", "Horizontal.TScrollbar"):
        e.configure(nome, background=c["botao"], troughcolor=c["painel"], arrowcolor=c["texto"], bordercolor=c["borda"])
    e.configure("TProgressbar", background=c["destaque"], troughcolor=c["painel"])
    # menu lateral
    e.configure("Lateral.TFrame", background=c["lateral"])
    e.configure("Grupo.Lateral.TLabel", background=c["lateral"], foreground=c["suave"], font=(FONTE, 8, "bold"))
    for nome, fundo, texto, peso in (("Lateral.TButton", c["lateral"], c["texto"], "normal"),
                                     ("Ativo.Lateral.TButton", c["destaque"], c["sobre"], "bold")):
        e.configure(nome, background=fundo, foreground=texto, anchor="w", padding=(10, 6), borderwidth=0,
                    bordercolor=fundo, lightcolor=fundo, darkcolor=fundo, font=(FONTE, 10, peso))
        e.map(nome, background=[("active", c["realce"] if peso == "normal" else fundo)],
              foreground=[("active", c["texto"] if peso == "normal" else texto)])
    for opcao, valor in (("background", c["campo"]), ("foreground", c["texto"]), ("selectBackground", c["destaque"]),
                         ("selectForeground", c["sobre"])):
        root.option_add("*TCombobox*Listbox." + opcao, valor)


def _todos(w):
    yield w
    for filho in w.winfo_children():
        yield from _todos(filho)


def aplicar(root):
    _estilos(root)
    pintar(root)
    if not getattr(root, "_pj_tema", False):
        root._pj_tema = True
        root.bind_all("<Map>", lambda ev: pintar(ev.widget), add="+")    # janelas e abas criadas depois
    for w in _todos(root):
        pintar(w)


def alternar(root):
    global _modo
    _modo = "claro" if modo() == "escuro" else "escuro"
    try:
        os.makedirs(os.path.dirname(_arquivo()), exist_ok=True)
        with open(_arquivo(), "w", encoding="utf-8") as fh:
            json.dump({"modo": _modo}, fh)
    except OSError:
        pass
    aplicar(root)
    for w in _todos(root):
        desenhar = getattr(w, "_desenhar", None)
        if callable(desenhar):
            desenhar()


class MenuLateral:
    """Troca as abas de um Notebook (com ou sem sub-abas) por um menu lateral que abre um grupo por vez.

    As telas continuam sendo as mesmas abas (F2, F8 e nb.select() seguem funcionando); só a faixa de abas some.
    Chamar depois de montar todas as abas.
    """

    def __init__(self, root, nb):
        aplicar(root)
        self.root, self.nb = root, nb
        self.lateral = ttk.Frame(root, style="Lateral.TFrame", padding=(8, 8))
        self.lateral.pack(side="left", fill="y", before=nb)
        self.titulo = ttk.Label(root, style="Titulo.TLabel", padding=(10, 8, 10, 4))
        self.titulo.pack(side="top", fill="x", before=nb)
        self.btn_tema = ttk.Button(self.lateral, style="Lateral.TButton", command=self._tema)
        self.btn_tema.pack(side="bottom", fill="x")
        self.grupos = []                                  # (aba, nome, sub-notebook, botao, quadro, [(aba, nome, botao)])
        nb.configure(style="SemAbas.TNotebook")
        for aba in nb.tabs():
            pai = root.nametowidget(aba)
            nome = nb.tab(aba, "text").strip()
            sub = next((f for f in pai.winfo_children() if isinstance(f, ttk.Notebook)), None)
            botao = ttk.Button(self.lateral, style="Lateral.TButton", width=25,
                               command=lambda a=aba: nb.select(a))
            botao.pack(fill="x", pady=(2, 0))
            quadro = ttk.Frame(self.lateral, style="Lateral.TFrame")
            itens = []
            if sub is not None:
                sub.configure(style="SemAbas.TNotebook")
                for filha in sub.tabs():
                    b = ttk.Button(quadro, style="Lateral.TButton", command=lambda s=sub, f=filha: s.select(f))
                    b.pack(fill="x")
                    itens.append((filha, sub.tab(filha, "text").strip(), b))
                sub.bind("<<NotebookTabChanged>>", self.marcar, add="+")
            self.grupos.append((aba, nome, sub, botao, quadro, itens))
        nb.bind("<<NotebookTabChanged>>", self.marcar, add="+")
        self.marcar()

    def marcar(self, _evento=None):
        atual = self.nb.select()
        for aba, nome, sub, botao, quadro, itens in self.grupos:
            aberto = aba == atual
            botao.configure(text=("▾ " if aberto else "▸ ") + nome.upper(),
                            style="Ativo.Lateral.TButton" if aberto and not itens else "Lateral.TButton")
            if aberto:
                quadro.pack(fill="x", after=botao)
                titulo = nome
            else:
                quadro.pack_forget()
            if sub is None:
                continue
            filha_atual = sub.select()
            for filha, rotulo, b in itens:
                ativa = filha == filha_atual
                b.configure(text=("   ▶  " if ativa else "        ") + rotulo,
                            style="Ativo.Lateral.TButton" if ativa else "Lateral.TButton")
                if ativa and aberto:
                    titulo = nome + "  ›  " + rotulo
        self.titulo.configure(text=titulo)
        self.btn_tema.configure(text="◐  Tema claro" if modo() == "escuro" else "◐  Tema escuro")

    def _tema(self):
        alternar(self.root)
        self.marcar()
