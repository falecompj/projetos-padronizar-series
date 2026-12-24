# -*- coding: utf-8 -*-
"""Botoes do bot SOMENTE abaixo da caixa de texto (teclado do Telegram), nunca presos a mensagem.

O bot continua montando os botoes como antes (inline_keyboard). Esta camada converte na saida e na entrada:
  saida(metodo, params)  -> (metodo, params) a enviar, ou None quando nao ha o que enviar;
  entrada(update)        -> transforma o texto do botao tocado no mesmo callback_query de antes.
O texto de cada botao e o seu destino ficam em teclado_baixo.json (sobrevive a reiniciar o bot)."""
import html
import json
import os
import threading

_ARQ = os.path.join(os.path.dirname(os.path.abspath(__file__)), "teclado_baixo.json")
_PREFIXO = "tb:"                     # id dos toques vindos do teclado: tb:<chat>
_AVISO = "👇 Opções atualizadas nos botões abaixo."


class Teclado:
    def __init__(self, arquivo=_ARQ):
        self.arquivo = arquivo
        self.trava = threading.RLock()
        self.mapa = {}               # chat -> {texto do botao: dado}
        self.tirar = set()           # chats cujo teclado deve sair na proxima mensagem sem botoes
        try:
            with open(arquivo, encoding="utf-8") as fh:
                self.mapa = json.load(fh)
        except (OSError, ValueError):
            pass

    def _gravar(self):
        try:
            with open(self.arquivo + ".tmp", "w", encoding="utf-8") as fh:
                json.dump(self.mapa, fh, ensure_ascii=False)
            os.replace(self.arquivo + ".tmp", self.arquivo)
        except OSError:
            pass                     # sem gravar, o mapa continua valendo em memoria

    def _montar(self, chat, linhas):
        """(teclado, mapa, links). Textos repetidos ganham (2), (3)... para nao se confundirem."""
        teclado, mapa, links = [], {}, []
        for linha in linhas or []:
            nova = []
            for bt in linha:
                texto = str(bt.get("text", "")).strip()
                if bt.get("url"):                      # o teclado de baixo nao abre links: vai no texto
                    links.append((texto, bt["url"]))
                    continue
                dado = bt.get("callback_data")
                if dado is None or not texto:
                    continue
                rotulo, n = texto, 2
                while rotulo in mapa and mapa[rotulo] != dado:
                    rotulo, n = "%s (%d)" % (texto, n), n + 1
                mapa[rotulo] = dado
                nova.append({"text": rotulo})
            if nova:
                teclado.append(nova)
        return teclado, mapa, links

    def saida(self, metodo, params):
        with self.trava:
            if metodo == "answerCallbackQuery":
                cid = str(params.get("callback_query_id") or "")
                if not cid.startswith(_PREFIXO):
                    return metodo, params              # botao antigo, ainda preso a uma mensagem
                if not params.get("text"):
                    return None
                return "sendMessage", {"chat_id": cid[len(_PREFIXO):], "text": params["text"]}
            if metodo not in ("sendMessage", "editMessageText", "editMessageReplyMarkup"):
                return metodo, params
            p = dict(params)
            chat = str(p.get("chat_id"))
            markup = p.get("reply_markup")
            if markup is None or "inline_keyboard" in markup:
                p.pop("reply_markup", None)
                teclado, mapa, links = self._montar(chat, (markup or {}).get("inline_keyboard"))
                if metodo == "editMessageReplyMarkup":
                    if not teclado:
                        self.tirar.add(chat)
                        return None
                    metodo, p = "sendMessage", {"chat_id": p["chat_id"], "text": _AVISO}
                elif links:
                    em_html = p.get("parse_mode") == "HTML"
                    texto = p.get("text", "") if em_html else html.escape(p.get("text", ""), quote=False)
                    p["text"] = texto + "".join('\n\n🔗 <a href="%s">%s</a>' % (html.escape(u), html.escape(t, quote=False))
                                                for t, u in links)
                    p["parse_mode"] = "HTML"
                if metodo == "editMessageText" and (teclado or p.get("message_id") is None):
                    metodo = "sendMessage"             # teclado de baixo so vai em mensagem nova
                    p.pop("message_id", None)
                if teclado:
                    p["reply_markup"] = {"keyboard": teclado, "resize_keyboard": True}
                    self.mapa[chat] = mapa
                    self.tirar.discard(chat)
                    self._gravar()
                elif metodo == "sendMessage" and chat in self.tirar:
                    p["reply_markup"] = {"remove_keyboard": True}
                    self._esquecer(chat)
            else:                                      # o bot pediu teclado proprio ou remocao
                self._esquecer(chat)
            return metodo, p

    def _esquecer(self, chat):
        self.tirar.discard(chat)
        if self.mapa.pop(chat, None) is not None:
            self._gravar()

    def entrada(self, update):
        msg = update.get("message") or {}
        texto, chat = msg.get("text"), msg.get("chat") or {}
        if not texto or not msg.get("from"):
            return update
        with self.trava:
            dado = self.mapa.get(str(chat.get("id")), {}).get(texto.strip())
        if dado is None:
            return update
        novo = {k: v for k, v in update.items() if k != "message"}
        novo["callback_query"] = {"id": _PREFIXO + str(chat.get("id")), "from": msg["from"], "data": dado,
                                  "message": {"chat": chat, "message_id": None, "date": msg.get("date")}}
        return novo


_PADRAO = Teclado()
saida = _PADRAO.saida
entrada = _PADRAO.entrada
