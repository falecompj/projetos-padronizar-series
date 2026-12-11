"""Pequenos utilitarios de tela compartilhados pelas abas (so depende de tkinter)."""


def ajustar_colunas(arv, minimo=60, maximo=520):
    """Ajusta as colunas de um Treeview: cada uma pega o tamanho do seu conteudo (cabecalho e celulas) e o conjunto e
    reduzido ou ampliado na mesma proporcao para ocupar exatamente a largura da tabela (sem cortar o texto, se couber)."""
    try:
        import tkinter.font as tkfont
        fonte = tkfont.nametofont('TkDefaultFont')
        disp = arv.winfo_width() - 6
        if disp < 150:                       # janela ainda nao desenhada
            return
        cols = list(arv['columns'])
        linhas = arv.get_children()[:300]
        pref = []
        for c in cols:
            w = fonte.measure(str(arv.heading(c, 'text'))) + 30
            for iid in linhas:
                w = max(w, fonte.measure(str(arv.set(iid, c))) + 18)
            pref.append(max(minimo, min(maximo, w)))
        esc = disp / max(1, sum(pref))
        for c, w in zip(cols, pref):
            arv.column(c, width=max(40, int(w * esc)), stretch=False)
    except Exception:
        pass
