"""
Aba "Buscar legenda": busca legendas de series no Legendas.net PELO NOME (antigo projeto "legendas", agora dentro do
Padronizar series). Usa legendas_client.py (precisa do pacote requests).

Fluxo: digite o nome da serie (e, se quiser, temporada e episodio) -> a lista "Series encontradas" mostra as series cujo
nome casa -> a certa e escolhida sozinha quando o nome bate exatamente, senao voce seleciona -> aparecem as legendas e a
URL do episodio. Credenciais: LEGENDAS_EMAIL / LEGENDAS_SENHA e (opcional) TMDB_API_KEY no .env.
"""

from __future__ import annotations

import json
import os
import queue
import re
import sys
import threading
import zipfile
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox, ttk
from typing import Any, Callable
from urllib.parse import unquote, urlsplit

import legendas_client as lc

BLUE = "#0954dd"     # cor do Legendas.net
WHITE = "#ffffff"

def _config_path() -> Path:
    """Arquivo de preferências (pasta de download fixada): %APPDATA%\\Legendas\\config.json (grava em qualquer lugar, inclusive no .exe)."""
    base = os.environ.get("APPDATA") or str(Path.home())
    return Path(base) / "Legendas" / "config.json"


def load_config() -> dict[str, Any]:
    try:
        return json.loads(_config_path().read_text(encoding="utf-8"))
    except Exception:
        return {}


def save_config(cfg: dict[str, Any]) -> None:
    try:
        p = _config_path()
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps(cfg, indent=2, ensure_ascii=False), encoding="utf-8")
    except Exception:
        pass                                # sem permissão de gravação: segue sem lembrar


POSTER_W, POSTER_H = 140, 210          # miniatura do pôster na tela


class AbaBuscarLegenda(ttk.Frame):
    def __init__(self, master, app=None, envs=None) -> None:
        super().__init__(master)
        self.app = app
        self._envs = envs or (lambda: [])      # funcao que devolve a lista de .env (mesma ordem de prioridade do programa)
        self.client: lc.LegendasClient | None = None
        self.series: list[dict[str, Any]] = []
        self.items: list[dict[str, Any]] = []
        self.links: list[dict[str, Any]] = []
        self.season: int | None = None          # dados da última busca
        self.episode: int | None = None
        self.episode_url = ""
        self._current_tmdb: Any = None          # série cujas legendas estão carregadas
        self._busy = False
        self._queue: queue.Queue = queue.Queue()
        self._action_buttons: list[ttk.Button] = []
        self._poster_cache: dict[Any, bytes] = {}   # TMDB ID -> imagem (miniatura)
        self._poster_img: Any = None                # referência (senão o Tk apaga a imagem)
        self._poster_q: queue.Queue = queue.Queue()

        self._build_ui()
        self.after(100, self._poll_queue)
        self.after(150, self._poll_poster)

    def _build_ui(self) -> None:
        pad = {"padx": 6, "pady": 4}

        # --- busca pelo nome -------------------------------------------------
        box = ttk.LabelFrame(self, text="Busca pelo nome da série")
        box.pack(fill="x", padx=10, pady=(10, 4))

        self.v_name = tk.StringVar()
        self.v_season = tk.StringVar()
        self.v_episode = tk.StringVar()

        ttk.Label(box, text="Nome da série").grid(row=0, column=0, sticky="e", **pad)
        e_name = ttk.Entry(box, textvariable=self.v_name, width=38)
        e_name.grid(row=0, column=1, sticky="w", **pad)
        self.e_name = e_name                # o botão Limpar devolve o foco para este campo
        ttk.Label(box, text="Temporada").grid(row=0, column=2, sticky="e", **pad)
        e_season = ttk.Entry(box, textvariable=self.v_season, width=7)
        e_season.grid(row=0, column=3, sticky="w", **pad)
        ttk.Label(box, text="Episódio").grid(row=0, column=4, sticky="e", **pad)
        e_episode = ttk.Entry(box, textvariable=self.v_episode, width=7)
        e_episode.grid(row=0, column=5, sticky="w", **pad)
        for entry in (e_name, e_season, e_episode):
            entry.bind("<Return>", lambda _e: self._search())

        self.btn_search = ttk.Button(box, text="Buscar", command=self._search)
        self.btn_search.grid(row=0, column=6, **pad)
        ttk.Button(box, text="Limpar", command=self._clear).grid(row=0, column=7, **pad)
        self._action_buttons.append(self.btn_search)

        # --- séries encontradas ---------------------------------------------
        sbox = ttk.LabelFrame(self, text="Séries encontradas (selecione a série certa)")
        sbox.pack(fill="x", padx=10, pady=4)
        scols = ("serie", "tmdb", "qtd", "fonte")
        self.tree_series = ttk.Treeview(sbox, columns=scols, show="headings",
                                        selectmode="browse", height=8)
        for col, text, width, anchor in (
            ("serie", "Série", 460, "w"), ("tmdb", "TMDB ID", 90, "center"),
            ("qtd", "Legendas no site", 130, "center"), ("fonte", "Fonte", 110, "center"),
        ):
            self.tree_series.heading(col, text=text)
            self.tree_series.column(col, width=width, anchor=anchor, stretch=(col == "serie"))
        sscroll = ttk.Scrollbar(sbox, orient="vertical", command=self.tree_series.yview)
        self.tree_series.configure(yscrollcommand=sscroll.set)
        # painel do pôster (à direita): imagem + botão de baixar logo abaixo
        pframe = ttk.Frame(sbox)
        pframe.pack(side="right", padx=(0, 8), pady=6)
        pbox = ttk.Frame(pframe, width=POSTER_W + 8, height=POSTER_H + 8, relief="groove")
        pbox.pack()
        pbox.pack_propagate(False)                 # tamanho fixo, com ou sem imagem
        self.lbl_poster = ttk.Label(pbox, text="Selecione\numa série", anchor="center",
                                    justify="center")
        self.lbl_poster.pack(fill="both", expand=True)
        btn_poster = ttk.Button(pframe, text="Baixar pôster", command=self._download_poster)
        btn_poster.pack(fill="x", pady=(4, 0))
        self._action_buttons.append(btn_poster)
        self.tree_series.pack(side="left", fill="x", expand=True, padx=(6, 0), pady=6)
        sscroll.pack(side="left", fill="y", padx=(0, 6), pady=6)
        self.tree_series.bind("<<TreeviewSelect>>", lambda _e: self._on_series_select())

        # --- legendas da série ---------------------------------------------
        res = ttk.LabelFrame(self, text="Legendas (duplo clique baixa o arquivo)")
        res.pack(fill="both", expand=True, padx=10, pady=4)

        cols = ("n", "serie", "te", "release", "uploader")
        self.tree = ttk.Treeview(res, columns=cols, show="headings", selectmode="browse",
                                 height=7)
        for col, text, width, anchor in (
            ("n", "#", 40, "center"), ("serie", "Série", 220, "w"),
            ("te", "T/E", 70, "center"), ("release", "Release", 460, "w"),
            ("uploader", "Uploader", 140, "w"),
        ):
            self.tree.heading(col, text=text)
            self.tree.column(col, width=width, anchor=anchor, stretch=(col == "release"))
        scroll = ttk.Scrollbar(res, orient="vertical", command=self.tree.yview)
        self.tree.configure(yscrollcommand=scroll.set)
        self.tree.pack(side="left", fill="both", expand=True, padx=(6, 0), pady=6)
        scroll.pack(side="right", fill="y", padx=(0, 6), pady=6)
        self.tree.bind("<<TreeviewSelect>>", lambda _e: self._on_select())
        self.tree.bind("<Double-1>", self._on_double_click)

        # --- URLs do item selecionado --------------------------------------
        urls = ttk.LabelFrame(self, text="URLs")
        urls.pack(fill="x", padx=10, pady=4)
        urls.columnconfigure(1, weight=1)

        self.v_url = {"page": tk.StringVar(), "detail": tk.StringVar()}
        rows = (
            ("page", "URL do episódio (pública)"),
            ("detail", "URL da legenda (pública)"),
        )
        for r, (key, label) in enumerate(rows):
            ttk.Label(urls, text=label).grid(row=r, column=0, sticky="e", **pad)
            ttk.Entry(urls, textvariable=self.v_url[key], state="readonly").grid(
                row=r, column=1, sticky="ew", **pad)
            ttk.Button(urls, text="Copiar", width=10,
                       command=lambda k=key: self._copy(k)).grid(row=r, column=2, **pad)
            if key == "detail":     # baixa a legenda selecionada (usa o login/JWT do cliente, igual ao botão de baixo)
                btn_row = ttk.Button(urls, text="Baixar", width=10, command=self._download)
                btn_row.grid(row=r, column=3, **pad)
                self._action_buttons.append(btn_row)

        self.v_autocopy = tk.BooleanVar(value=True)   # ligada por padrão
        ttk.Checkbutton(
            urls, text="Copiar a URL do episódio automaticamente assim que retornar",
            variable=self.v_autocopy,
        ).grid(row=2, column=1, sticky="w", **pad)

        # --- pasta de download -----------------------------------------------
        cfg = load_config()
        self.v_dest = tk.StringVar(value=cfg.get("dest_dir") or str(Path(lc.DEST_DIR).resolve()))
        self.v_fix = tk.BooleanVar(value=bool(cfg.get("fixar")) and bool(cfg.get("dest_dir")))
        dbox = ttk.LabelFrame(self, text="Pasta de download")
        dbox.pack(fill="x", padx=10, pady=4)
        dbox.columnconfigure(0, weight=1)
        ttk.Entry(dbox, textvariable=self.v_dest, state="readonly").grid(row=0, column=0, sticky="ew", **pad)
        ttk.Button(dbox, text="Alterar...", width=10, command=self._pick_dest).grid(row=0, column=1, **pad)
        ttk.Checkbutton(dbox, text="Fixar esta pasta (baixar sem perguntar)", variable=self.v_fix,
                        command=self._save_dest).grid(row=0, column=2, sticky="w", **pad)

        # --- ações ---------------------------------------------------------
        actions = ttk.Frame(self)
        actions.pack(fill="x", padx=10, pady=(0, 4))
        btn_dl = ttk.Button(actions, text="Baixar arquivo selecionado", command=self._download)
        btn_dl.pack(side="left", padx=(0, 6))
        btn_json = ttk.Button(actions, text="Salvar links em JSON", command=self._save_json)
        btn_json.pack(side="left")
        btn_name = ttk.Button(actions, text="Copiar nome da legenda", command=self._copy_name)
        btn_name.pack(side="left", padx=(6, 0))
        self._action_buttons += [btn_dl, btn_json, btn_name]

        # --- status --------------------------------------------------------
        self.v_status = tk.StringVar(value="Pronto.")
        lbl_status = ttk.Label(self, textvariable=self.v_status, relief="sunken", anchor="w")

        # Ao redimensionar, só a lista de legendas encolhe: status, ações, pasta e URLs ficam presos embaixo
        # (empacotados antes da lista, para nunca serem cortados).
        for w in (lbl_status, actions, dbox, urls):
            w.pack_forget()
        lbl_status.pack(side="bottom", fill="x")
        actions.pack(side="bottom", fill="x", padx=10, pady=(0, 4))
        dbox.pack(side="bottom", fill="x", padx=10, pady=4)
        urls.pack(side="bottom", fill="x", padx=10, pady=4)
        res.pack_forget()
        res.pack(side="top", fill="both", expand=True, padx=10, pady=4)

        self._aplicar_env()
        if not lc.PASSWORD:
            self.v_status.set("Atenção: defina LEGENDAS_SENHA (e LEGENDAS_EMAIL) no .env.")

    # ------------------------------------------------------------- helpers
    def _status(self, text: str) -> None:
        self.v_status.set(text)

    def _set_busy(self, busy: bool, message: str = "") -> None:
        self._busy = busy
        state = "disabled" if busy else "normal"
        for btn in self._action_buttons:
            btn.configure(state=state)
        self.configure(cursor="watch" if busy else "")
        if message:
            self._status(message)

    def _run(self, work: Callable[[], Any], done: Callable[[Any, Exception | None], None],
             message: str) -> bool:
        """Executa 'work' em uma thread para não travar a janela. False se já há tarefa."""
        if self._busy:
            return False
        self._set_busy(True, message)

        def target() -> None:
            try:
                outcome: tuple[Any, Exception | None] = (work(), None)
            except Exception as exc:  # repassa qualquer erro para a thread da UI
                outcome = (None, exc)
            self._queue.put((done, outcome))

        threading.Thread(target=target, daemon=True).start()
        return True

    def _poll_queue(self) -> None:
        try:
            while True:
                done, (result, error) = self._queue.get_nowait()
                self._set_busy(False)
                done(result, error)
        except queue.Empty:
            pass
        self.after(100, self._poll_queue)

    def _aplicar_env(self) -> None:
        """Passa LEGENDAS_EMAIL / LEGENDAS_SENHA / TMDB_API_KEY do .env do programa para o cliente."""
        def pega(chave: str) -> str:
            for d in self._envs():
                v = (d.get(chave) or "").strip().strip('"').strip("'")
                if v:
                    return v
            return ""
        lc.EMAIL = pega("LEGENDAS_EMAIL") or lc.EMAIL
        lc.PASSWORD = pega("LEGENDAS_SENHA") or lc.PASSWORD
        lc.TMDB_API_KEY = pega("TMDB_API_KEY") or lc.TMDB_API_KEY

    def _get_client(self) -> lc.LegendasClient:
        self._aplicar_env()
        if not lc.PASSWORD:
            raise lc.LegendasError("Defina LEGENDAS_SENHA (e LEGENDAS_EMAIL) no .env.")
        if self.client is None or (self.client.email, self.client.password) != (lc.EMAIL, lc.PASSWORD):
            self.client = lc.LegendasClient(lc.EMAIL, lc.PASSWORD)
        return self.client

    @staticmethod
    def _to_int(text: str, label: str, minimum: int) -> int | None:
        text = text.strip()
        if not text:
            return None
        try:
            value = int(text)
        except ValueError:
            raise ValueError(f"{label}: digite um número inteiro.") from None
        if value < minimum:
            raise ValueError(f"{label}: valor fora do intervalo permitido.")
        return value

    def _selected_index(self, tree: ttk.Treeview) -> int | None:
        sel = tree.selection()
        return int(sel[0]) if sel else None

    def _clear_urls(self, keep_page: str = "") -> None:
        self.v_url["page"].set(keep_page)
        self.v_url["detail"].set("")

    def _clear_results(self) -> None:
        self.tree.delete(*self.tree.get_children())
        self.items, self.links = [], []

    def _episode_hint(self) -> str:
        """Texto de status sobre a URL do episódio."""
        if self.episode_url:
            return " A URL do episódio está pronta para copiar."
        if self.season is None or self.episode is None:
            return " Informe temporada e episódio para obter a URL do episódio."
        return ""

    # ---------------------------------------------------------------- ações
    def _clear(self) -> None:
        for var in (self.v_name, self.v_season, self.v_episode):
            var.set("")
        self.e_name.focus_set()             # cursor direto no nome da série

    def _search(self) -> None:
        """Etapa 1: busca pelo nome e lista as séries encontradas."""
        name = self.v_name.get().strip()
        try:
            season = self._to_int(self.v_season.get(), "Temporada", 0)
            episode = self._to_int(self.v_episode.get(), "Episódio", 0)
        except ValueError as exc:
            messagebox.showwarning("Dado inválido", str(exc))
            return
        if not name:
            messagebox.showwarning("Nome obrigatório", "Informe o nome da série.")
            return

        self.season, self.episode = season, episode
        self.episode_url = ""
        self._current_tmdb = None
        self.series = []
        self.tree_series.delete(*self.tree_series.get_children())
        self._clear_results()
        self._clear_urls()

        def work() -> dict[str, Any]:
            return lc.search_series(self._get_client(), name)

        self._run(work, lambda res, err: self._search_done(res, err, name),
                  "Buscando séries (lendo todas as páginas)...")

    def _search_done(self, info: Any, error: Exception | None, name: str) -> None:
        if error is not None:
            self._status("Erro na busca de séries.")
            messagebox.showerror("Erro na busca", str(error))
            return

        self.series = info["series"]
        for n, s in enumerate(self.series):
            self.tree_series.insert("", "end", iid=str(n), values=(
                s["name"], s["tmdb_id"], s["count"], s["source"]))

        extra = ""
        if info["truncated"]:
            extra = (f" Aviso: lidas só {info['total_items']} legendas (limite de "
                     f"{lc.MAX_PAGES} páginas); a série pode estar mais adiante.")

        if not self.series:
            self._status("Nenhuma série encontrada com esse nome no Legendas.net."
                         + ("" if lc.TMDB_API_KEY else
                            " Dica: configure TMDB_API_KEY no legendas_client.py.") + extra)
            return

        pick = lc.auto_pick(self.series)
        if pick is None:
            self._status(f"{len(self.series)} séries possíveis e nenhuma com o nome exato: "
                         f"selecione a série certa na lista.{extra}")
            return

        index = next(i for i, s in enumerate(self.series) if s["tmdb_id"] == pick)
        self.tree_series.selection_set(str(index))
        self.tree_series.focus(str(index))
        self._load_series(pick, extra)

    def _on_series_select(self) -> None:
        idx = self._selected_index(self.tree_series)
        if idx is None or idx >= len(self.series):
            return
        tid = self.series[idx]["tmdb_id"]
        self._show_poster(tid)
        if tid != self._current_tmdb:          # evita recarregar a série já carregada
            self._load_series(tid)

    def _load_series(self, tmdb_id: Any, extra: str = "") -> None:
        """Etapa 2: URL do episódio (imediata) + legendas da série escolhida."""
        season, episode = self.season, self.episode
        self.episode_url = lc.episode_page_url(tmdb_id, season, episode) or ""
        self._clear_results()
        self._clear_urls(keep_page=self.episode_url)

        def work() -> dict[str, Any]:
            return lc.episode_for_series(self._get_client(), tmdb_id, season, episode)

        started = self._run(work,
                            lambda res, err: self._series_done(res, err, tmdb_id, extra),
                            "Buscando legendas da série...")
        if not started:
            return
        self._current_tmdb = tmdb_id
        if self.episode_url and self.v_autocopy.get():
            self._copy("page")                  # já copia: vale mesmo se a API falhar

    def _series_done(self, res: Any, error: Exception | None, tmdb_id: Any,
                     extra: str) -> None:
        if tmdb_id != self._current_tmdb:       # o usuário já escolheu outra série
            return
        if error is not None:
            # a busca falhou, mas a URL do episódio (se calculada) continua disponível
            self._status("Erro ao buscar as legendas." + self._episode_hint())
            messagebox.showerror("Erro ao buscar as legendas", str(error))
            return

        items = res["items"]
        self.items = items
        self.links = [lc.build_links(i) for i in items]
        for n, it in enumerate(items):
            self.tree.insert("", "end", iid=str(n), values=(
                n + 1, it.get("name"), f"S{it.get('season')}E{it.get('episode')}",
                it.get("release_name"), it.get("uploader")))

        notes = (" " + res["note"] if res["note"] else "") + extra
        if res["truncated"]:
            notes += f" Aviso: leitura limitada a {lc.MAX_PAGES} páginas."
        if items:
            self.tree.selection_set("0")
            self.tree.focus("0")
            self._on_select(copy=False)
            status = f"{len(items)} legenda(s).{notes}{self._episode_hint()}"
        else:
            status = (f"Nenhuma legenda encontrada para essa série/episódio.{notes}"
                      f"{self._episode_hint()}")
        if self.v_autocopy.get() and self.v_url["page"].get():
            self._copy("page", announce=False)
            status += " (URL do episódio copiada)"
        self._status(status)

    def _on_select(self, copy: bool = True) -> None:
        idx = self._selected_index(self.tree)
        if idx is None or idx >= len(self.links):
            return
        link = self.links[idx]
        # Com temporada+episódio informados, a URL é SEMPRE a do episódio pedido (os pacotes
        # de temporada vêm marcados como episódio 1); sem eles, a página da própria legenda.
        self.v_url["page"].set(self.episode_url or link.get("page_url") or "")
        self.v_url["detail"].set(link.get("detail_url") or "")
        if copy and self.v_autocopy.get():
            self._copy("page")

    def _copy(self, key: str, announce: bool = True) -> None:
        text = self.v_url[key].get().strip()
        names = {"page": "URL do episódio", "detail": "URL da legenda"}
        if not text:
            self._status("Nada para copiar: escolha a série/legenda"
                         + (" e informe temporada e episódio." if key == "page" else "."))
            return
        self.clipboard_clear()
        self.clipboard_append(text)
        self.update()  # mantém o conteúdo na área de transferência
        if announce:
            self._status(f"{names[key]} copiada para a área de transferência.")

    @staticmethod
    def _clean_name(raw: str) -> str:
        """S.W.A.T.Exiles.S01E08.1080p.WEB.h264-ETHEL(.srt) -> S W A T Exiles S01E08  (sem pontos, só até o número do episódio).
        Sem marcação SxxEyy no nome, devolve o nome inteiro (sem pontos)."""
        name = re.sub(r"\.(srt|zip|rar|7z)$", "", (raw or "").strip(), flags=re.I)
        name = re.sub(r"\s+", " ", name.replace(".", " ")).strip()
        m = re.search(r"\bS\d{1,2}E\d{1,3}(?:E\d{1,3})*\b", name, flags=re.I)
        return name[:m.end()] if m else name

    def _copy_name(self) -> None:
        """Copia o nome da legenda selecionada, sem os pontos e só até o número do episódio (ex.: S W A T Exiles S01E08)."""
        idx = self._selected_index(self.tree)
        if idx is None or idx >= len(self.items):
            self._status("Nada para copiar: selecione uma legenda na lista.")
            return
        item = self.items[idx]
        raw = item.get("release_name") or unquote(urlsplit(item.get("path") or "").path.rsplit("/", 1)[-1])
        name = self._clean_name(raw)
        if not name:
            self._status("A legenda selecionada não tem nome para copiar.")
            return
        self.clipboard_clear()
        self.clipboard_append(name)
        self.update()  # mantém o conteúdo na área de transferência
        self._status(f"Nome copiado: {name}")

    def _save_dest(self) -> None:
        save_config({"dest_dir": self.v_dest.get(), "fixar": bool(self.v_fix.get())})

    def _pick_dest(self) -> None:
        """Escolhe a pasta de download; ao escolher, ela já fica fixada (desmarque para voltar a perguntar)."""
        initial = Path(self.v_dest.get() or lc.DEST_DIR)
        initial.mkdir(parents=True, exist_ok=True)
        folder = filedialog.askdirectory(title="Pasta de download", initialdir=str(initial))
        if folder:
            self.v_dest.set(str(Path(folder)))
            self.v_fix.set(True)
            self._save_dest()
            self._status(f"Pasta de download fixada: {self.v_dest.get()}")

    def _on_double_click(self, event: Any) -> None:
        """Duplo clique numa legenda da lista: baixa o arquivo (igual ao botão 'Baixar arquivo selecionado')."""
        if self._busy or self.tree.identify_region(event.x, event.y) != "cell":
            return                                       # ocupado, ou clique no cabeçalho/barra de rolagem
        row = self.tree.identify_row(event.y)
        if not row:
            return
        self.tree.selection_set(row)
        self.tree.focus(row)
        self._download()

    def _download(self) -> None:
        idx = self._selected_index(self.tree)
        if idx is None:
            messagebox.showinfo("Baixar", "Selecione uma legenda na lista.")
            return
        item = self.items[idx]
        destino = self._destino_na_serie(item)           # serie ja existe em C:\Series: salva ao lado dos episodios
        folder = self.v_dest.get().strip()
        if destino:
            folder = destino[0]
        elif not (self.v_fix.get() and folder):         # pasta fixada: baixa direto, sem perguntar
            initial = Path(folder or lc.DEST_DIR)
            initial.mkdir(parents=True, exist_ok=True)
            folder = filedialog.askdirectory(title="Pasta de destino", initialdir=str(initial))
            if not folder:
                return
            self.v_dest.set(str(Path(folder)))          # lembra a última pasta usada (como sugestão)
            self._save_dest()

        def work() -> Path:
            path = self._get_client().download_tv(item, dest_dir=folder)
            return self._nomear_na_serie(path, destino[1]) if destino else path

        def done(path: Any, error: Exception | None) -> None:
            if error is not None:
                self._status("Erro no download.")
                messagebox.showerror("Erro no download", str(error))
                return
            onde = "na pasta da série" if destino else "em"
            self._status(f"Arquivo salvo {onde}: {path}")
            messagebox.showinfo("Download concluído", f"Arquivo salvo {onde}:\n{path}")

        self._run(work, done, "Baixando arquivo...")

    def _destino_na_serie(self, item: dict[str, Any]) -> tuple[str, str] | None:
        """(pasta, nome sem extensão) se a série da legenda já existe na biblioteca do Controle de séries; senão None."""
        achar = getattr(self.app, "destino_legenda", None)
        if achar is None:
            return None
        try:
            return achar(item.get("name") or "", item.get("season"), item.get("episode"))
        except Exception:
            return None

    @staticmethod
    def _nomear_na_serie(path: Path, base: str) -> Path:
        """Deixa a legenda com o nome padrão do episódio (abre o .zip se vier compactado). Não sobrescreve legenda existente."""
        alvo = path.with_name(base + ".srt")
        if alvo.exists() and alvo != path:
            return path                                  # já existe legenda desse episódio: mantém o nome do site
        if path.suffix.lower() == ".zip":
            try:
                with zipfile.ZipFile(path) as z:
                    srts = [n for n in z.namelist() if n.lower().endswith(".srt")]
                    if srts:
                        alvo.write_bytes(z.read(srts[0]))
                        path.unlink()
                        return alvo
            except zipfile.BadZipFile:
                pass
            return path
        if path.suffix.lower() == ".srt":
            path.replace(alvo)
            return alvo
        return path

    def _show_poster(self, tmdb_id: Any) -> None:
        """Mostra a miniatura do pôster da série (busca em segundo plano, com cache)."""
        self._poster_want = tmdb_id
        if tmdb_id in self._poster_cache:
            self._render_poster(self._poster_cache[tmdb_id])
            return
        self._poster_img = None
        self.lbl_poster.configure(image="", text="Carregando\npôster...")

        def work() -> None:
            try:
                data = lc.fetch_poster_bytes(tmdb_id, "w342")
                self._poster_q.put((tmdb_id, data, ""))
            except Exception as exc:
                self._poster_q.put((tmdb_id, None, str(exc)))

        threading.Thread(target=work, daemon=True).start()

    def _poll_poster(self) -> None:
        try:
            while True:
                tid, data, err = self._poster_q.get_nowait()
                if data:
                    self._poster_cache[tid] = data
                if tid != getattr(self, "_poster_want", None):
                    continue                      # o usuário já escolheu outra série
                if data:
                    self._render_poster(data)
                else:
                    self._poster_img = None
                    self.lbl_poster.configure(image="", text="Sem pôster")
                    self._status(f"Pôster: {err}")
        except queue.Empty:
            pass
        self.after(150, self._poll_poster)

    def _render_poster(self, data: bytes) -> None:
        try:
            import io
            from PIL import Image, ImageTk
            img = Image.open(io.BytesIO(data))
            img.thumbnail((POSTER_W, POSTER_H))
            self._poster_img = ImageTk.PhotoImage(img)
            self.lbl_poster.configure(image=self._poster_img, text="")
        except ImportError:
            self._poster_img = None
            self.lbl_poster.configure(image="", text="Instale o\nPillow para\nver o pôster")
        except Exception:
            self._poster_img = None
            self.lbl_poster.configure(image="", text="Pôster\ninválido")

    def _download_poster(self) -> None:
        """Baixa o pôster da série selecionada (TMDB) como poster.jpg na pasta de download."""
        idx = self._selected_index(self.tree_series)
        if idx is None or idx >= len(self.series):
            messagebox.showinfo("Pôster", "Selecione uma série na lista de séries.")
            return
        serie = self.series[idx]
        folder = self.v_dest.get().strip() or lc.DEST_DIR
        target = Path(folder) / "poster.jpg"
        if target.exists() and not messagebox.askyesno(
                "Pôster", f"Já existe um poster.jpg em:\n{folder}\n\nSubstituir?"):
            return

        def work() -> Path:
            return lc.download_poster(serie["tmdb_id"], folder)

        def done(path: Any, error: Exception | None) -> None:
            if error is not None:
                self._status("Erro ao baixar o pôster.")
                messagebox.showerror("Erro ao baixar o pôster", str(error))
                return
            self._status(f"Pôster salvo em: {path}")
            messagebox.showinfo("Pôster salvo", f"Pôster de \"{serie.get('name')}\" salvo em:\n{path}")

        self._run(work, done, "Baixando pôster...")

    def _save_json(self) -> None:
        if not self.links:
            messagebox.showinfo("Salvar links", "Faça uma busca antes.")
            return
        target = filedialog.asksaveasfilename(
            title="Salvar links", defaultextension=".json", initialfile="links.json",
            filetypes=[("JSON", "*.json"), ("Todos os arquivos", "*.*")])
        if not target:
            return
        Path(target).write_text(json.dumps(self.links, indent=2, ensure_ascii=False),
                                encoding="utf-8")
        self._status(f"Links salvos em: {target}")
