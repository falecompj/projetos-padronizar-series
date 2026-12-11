"""Paleta unica do Controle de series, pensada para daltonismo (protanopia/deuteranopia/tritanopia).
Pares de cores seguros: AZUL x LARANJA (diferem em tom E em luminosidade). Evite verde x vermelho/laranja.
Mesmo assim, nenhuma informacao depende so da cor: sempre ha texto (erro:, baixada:, PROXIMO...) ou negrito junto."""

AZUL = '#1d4ed8'            # ok / baixada / proximo a assistir / informativo
LARANJA = '#b45309'         # alerta / erro / novo / pendente
CINZA = '#6b7280'           # inativo / pausado
CINZA_TEXTO = '#555555'     # texto secundario (legivel no fundo claro)
NEGRITO = ('Segoe UI', 9, 'bold')   # reforco nao colorido em linhas de alerta/erro
