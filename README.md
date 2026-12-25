# Controle de séries

Organiza as séries baixadas, controla o que já foi assistido e busca/baixa as legendas, numa janela (Tkinter). Reúne os antigos projetos *Padronizar séries* e *Legendas*. Usa a biblioteca padrão do Python; só a aba **Buscar legenda** precisa do pacote `requests` (sem ele, as outras abas funcionam normalmente).

## O que tem aqui

| Arquivo | Para quê |
|---|---|
| `padronizar_nomes_gui.py` | Programa (abas **Padronizar**, **Para assistir**, **Séries**, **Legendas**, **Buscar legenda**, **Estatísticas**, **Qualidade** e **Manutenção**) |
| `padronizar_painel.py` | Telas das abas Séries, Estatísticas e Qualidade e o ajuste de sincronia de legenda |
| `padronizar_extras.py` | Lógica sem tela: TMDB (calendário), Jellyfin, ajuste de `.srt`, painel por série, duplicados, estatísticas, legendas automáticas |
| `padronizar_telas.py` | Aba Manutenção (telas de cadastro e consulta) |
| `padronizar_db.py` | Banco de dados SQLite (grupos, exceções, histórico, assistidas, estado das legendas) |
| `legendas_serie.py` | Cliente do Legendas.net usado nas legendas automáticas e na aba Legendas |
| `legendas_busca.py` | Aba **Buscar legenda** (antigo programa *Legendas*): busca pelo nome da série, escolhe a série, lista as legendas, baixa, copia URL/nome, baixa o pôster |
| `legendas_client.py` | Cliente completo da API do Legendas.net usado pela aba Buscar legenda (também roda em linha de comando: `python legendas_client.py`) |
| `requirements.txt` | `requests` (aba Buscar legenda) |
| `icone.ico` | Ícone da janela e do `.exe` |

O programa **não fica na pasta das séries**: ele trabalha em `C:\Séries` (ou na pasta definida em `SERIES_PASTA`). Os dados ficam no banco `padronizar.db`, em `C:\Projetos\controle-series\_Organizador` (ou `padronizar-series`, o nome antigo da pasta, enquanto ela não for renomeada; pasta fora do Git; mude com `ORGANIZADOR_PASTA` no `.env`). Na primeira abertura o programa move para lá o que ainda estiver em `C:\Séries\_Organizador`.

## Banco de dados (SQLite)

Tudo fica em um arquivo, `_Organizador\padronizar.db` (módulo `sqlite3` do Python, sem instalar nada). Para consultar por fora, use o *DB Browser for SQLite*.

| Tabela | Substitui | Conteúdo |
|---|---|---|
| `config` | `padronizar_config.txt` | segundos para considerar o arquivo pronto, pasta por série |
| `grupos` | `padronizar_grupos.txt` | série → grupo (`ativo = 0` = comentada, valor `???` = série nova sem grupo) |
| `excecoes` | `padronizar_excecoes.txt` | nome automático → nome correto |
| `ultimos_vistos` | `ultimos_vistos.txt` | último episódio visto de cada série (`S05E10`) |
| `renomeacoes` | `renomeacao_log.csv` | histórico de renomeações; `desfeito_em` preenchido = já desfeita |
| `assistidas` | `assistidas_log.csv` | episódios marcados como Assistida |
| `legendas_estado` | `legendas_estado.json` | código TMDB de cada série |
| `backups_texto` | `.bak` | cópia do texto anterior a cada edição de grupos/exceções/últimos vistos |
| `series_info` | novo | status (acompanhando, pausada, abandonada, finalizada), nota e observação de cada série |
| `calendario` | novo | último episódio exibido e próximo lançamento de cada série (TMDB) |
| `legenda_auto` | novo | tentativas da busca automática de legendas por episódio |

- **Primeira abertura:** os arquivos antigos são importados e movidos para `_Organizador\backups\pre_banco_<data>`; a janela mostra quantas linhas entraram.
- **Editar grupos / exceções / Informar últimos vistos** continuam abrindo um texto `Série = Valor`, mas agora gravam no banco (o texto anterior vai para `backups_texto`).
- **Backup do banco:** copie `padronizar.db` (um arquivo só).
- `legendas_erros.log` continua sendo arquivo de texto.
- O desfazer agora é só do programa Python; o script PowerShell antigo (`renomeacao_log.csv`) não é mais lido.

## Aba Manutenção

Telas para cuidar dos dados sem editar texto (cada alteração guarda o estado anterior em **Backups**):

| Sub-aba | Para quê |
|---|---|
| Séries e grupos | lista todas as séries com o grupo; série nova aparece como **Pendente** (laranja). Escolha o grupo, **Salvar**; **Novo** / **Excluir** |
| Padrão de nome | exceções (nome automático → nome correto) e um **testador**: cole um nome de arquivo e veja o nome final e a pasta de destino |
| Últimos vistos | último episódio visto de cada série (temporada e episódio); **Adicionar séries dos grupos** |
| Assistidos | histórico de tudo que foi marcado como Assistida, com busca, resumo por série e **Remover do histórico** (corrige o "último visto") |
| Configuração | segundos para considerar o arquivo pronto, pasta por série; informações do banco, **Fazer cópia do banco** (em `_Organizador\backups`), **Compactar banco**, **Exportar dados** e **Importar dados de outro banco** (junta, sem apagar) |
| Automações | legendas automáticas (intervalo, nova tentativa), avisar o Jellyfin, baixa automática pelo Jellyfin, intervalo do calendário; mostra quais chaves do `.env` estão preenchidas e testa Jellyfin e TMDB |
| Backups | textos anteriores de grupos/exceções/últimos vistos: **Ver texto** e **Restaurar** |

Código das telas: `padronizar_telas.py` (fica ao lado do programa).

## Usar os dados em dois computadores (casa e trabalho)

O banco (`padronizar.db`) é um arquivo local de cada computador. Duas formas de ter os mesmos dados:

1. **Exportar / Importar** (Manutenção > Configuração): em um PC, **Exportar dados** gera um `.db`; no outro, **Importar dados de outro banco**. Importar **junta** sem apagar nada: entram grupos, exceções, séries com status/nota, assistidos e estado das legendas que faltam; em *últimos vistos* vale o episódio mais adiante; o calendário fica com o mais recente. Não entram a configuração, o histórico de renomeações (são arquivos do outro PC) e os backups. Antes de importar, o programa guarda `_Organizador\backups\antes_importar_<data>.db`. Pode importar de novo sem duplicar.
2. **Um banco só**: copie o `padronizar.db` para uma pasta sincronizada (Meu Drive) e, nos dois PCs, coloque `ORGANIZADOR_PASTA=<essa pasta>` no `.env`. Não abra o programa nos dois PCs ao mesmo tempo.

## Chaves no `.env` (nada fica fixo no código)

Em `C:\Projetos\.env` (ou ao lado do programa), além de `SERIES_PASTA`, `ORGANIZADOR_PASTA` e `LEGENDAS_EMAIL` / `LEGENDAS_SENHA`:

| Chave | Para quê |
|---|---|
| `TMDB_API_KEY` | calendário de lançamentos e alerta de episódio novo (chave grátis em themoviedb.org > Configurações > API; aceita a chave v3 ou o token v4 que começa com `eyJ`) |
| `JELLYFIN_URL` | endereço do Jellyfin, ex.: `http://localhost:8096` |
| `JELLYFIN_API_KEY` | Painel do Jellyfin > Chaves de API |
| `JELLYFIN_USUARIO` | usuário do Jellyfin que assiste ("Eu") |
| `JELLYFIN_USUARIO_ESPOSA` | opcional: em "Eu e Esposa" só conta como visto o que os dois viram |
| `SUBDL_API_KEY` | chave do subdl.com: segunda fonte de legendas pt-BR, usada quando o Legendas.net não tem a legenda |
| `SUBDL_IDIOMAS` | opcional: código de idioma do SubDL (padrão `BR_PT`; **Testar SubDL** em Manutenção > Automações mostra o código que o SubDL informa para português do Brasil) |

## Aba Séries

Uma linha por série (grupos + o que está nas pastas): **último visto**, **próximo a ver**, quantos episódios **na fila**, **faltando** (buracos entre o próximo a ver e o último que está na pasta), **próximo lançamento** (TMDB) e **alerta**. Laranja = episódio novo que saiu e não está na pasta; azul = nada na fila para assistir; cinza = série pausada/abandonada/finalizada. O título da janela mostra quantas séries têm episódio novo.

- **Atualizar calendário (TMDB)** consulta o TMDB (em segundo plano); ao abrir o programa, se o calendário estiver velho (padrão 12 h), atualiza sozinho.
- Embaixo: **status** (acompanhando, pausada, abandonada, finalizada) e **observação** de cada série (a nota foi retirada da tela). A caixa **Ajustar colunas à janela** encaixa as colunas na largura da tabela (desmarcada, use a barra de rolagem). Séries que não estão "acompanhando" ficam fora dos alertas, do calendário, da busca de legendas e das legendas automáticas.
- Em **Para assistir**, o cartão do próximo episódio de cada série fica com borda grossa e a marca `>> PROXIMO A ASSISTIR`.

## Aba Estatísticas

Total de episódios assistidos, no mês e nos últimos 30 dias, gráfico por mês (12 meses), séries mais assistidas e o espaço em disco por série (com o espaço livre do disco e quanto ocupam os episódios já vistos que continuam na pasta). Vem da tabela `assistidas`.

## Aba Qualidade

**Verificar** lista: **Faltando** (episódios que faltam), **Duplicado** (mais de um vídeo do mesmo episódio; fica o maior arquivo) e **Ja visto** (episódio até o último visto que ainda está na pasta). Nada é apagado sozinho: selecione e **Remover selecionados** (Lixeira, se estiver ligada em Para assistir).

## Jellyfin

- Depois de mover arquivos (Padronizar), baixar legendas ou remover arquivos, o programa pede ao Jellyfin para atualizar a biblioteca (no máximo uma vez a cada 20 s; desligue em Manutenção > Automações).
- **Para assistir > Sincronizar com o Jellyfin**: o que o Jellyfin já marcou como visto vira "Assistida" aqui (mostra a lista e pergunta). Com **Marcar como assistido sem perguntar** (Automações) e o monitor ligado, faz isso sozinho a cada 10 min (sempre Lixeira).

## Aba Padronizar

- Lê a pasta a cada atualização e renomeia para `Nome da Serie SxxEyy.ext` (vídeo e legenda).
- Move para `<Grupo>\<Série>\episódio`, onde o grupo vem da tabela `grupos` (`Série = Grupo`, ex.: `Eu` e `Eu e Esposa`). A subpasta por série é para o Jellyfin agrupar os episódios.
- Não mexe em arquivo que ainda está sendo baixado (tamanho mudando, alterado há pouco, arquivo `.part` ao lado, em uso por outro programa).
- Série nova, sem grupo, é registrada comentada em **Editar grupos** (`# Série = ???`) para você escolher o grupo.
- Tem monitoramento automático da pasta, **Desfazer último lote** (usa a tabela `renomeacoes`) e edição das configurações com backup do texto anterior no banco.

## Aba Para assistir

- Um cartão por episódio, só com **série, temporada e episódio**, lendo as pastas dos grupos. Há busca por nome e **Atualizar**; a lista também atualiza ao abrir a aba.
- No topo: os totais de episódios por grupo (`Eu: N | Eu e Esposa: N | Total: N`).
- Ao marcar **Assistida**, o vídeo e a legenda do episódio são removidos e a lista é atualizada. A pasta da série some se ficar vazia; a pasta do grupo nunca é apagada.
- **Enviar para a Lixeira** (ligado por padrão) e **Perguntar antes de apagar** (ligado por padrão). Sem a Lixeira a exclusão é definitiva. Se o vídeo for maior que o limite da Lixeira, o Windows apaga direto.
- Episódio em download aparece como "Baixando" e não pode ser marcado.
- Cada remoção fica na tabela `assistidas` do banco.

## Pasta das séries

O programa procura a pasta nesta ordem:

1. argumento: `python padronizar_nomes_gui.py D:\MinhasSeries`;
2. variável `SERIES_PASTA` (ambiente ou `.env`: ao lado do programa ou em `C:\Projetos\.env`);
3. `C:\Séries`, se existir;
4. a própria pasta do programa.

## Aba Buscar legenda (antigo programa Legendas)

Digite o nome da série (e, se quiser, temporada e episódio): a lista mostra as séries encontradas (a certa é escolhida sozinha quando o nome bate exatamente) e depois as legendas e a URL do episódio. Duplo clique numa legenda baixa o arquivo (na pasta fixada, se a opção estiver marcada, ou perguntando). Credenciais no `.env` da raiz de `C:\Projetos`: `LEGENDAS_EMAIL`, `LEGENDAS_SENHA` e, opcionalmente, `TMDB_API_KEY` (completa a lista com séries do TMDB e baixa o pôster). A pasta de download escolhida fica em `%APPDATA%\Legendas\config.json`.

## Uso

```powershell
python padronizar_nomes_gui.py
```

## Gerar o executável

Pelo `gerar_exes.ps1` da raiz de `C:\Projetos`:

```powershell
.\gerar_exes.ps1 -Somente ControleSeries
```

Gera `dist\ControleSeries.exe` e, por padrão, move para `C:\Automações` (a versão anterior vai para `_antigos`). O programa não usa senhas; se o `.exe` ficar em outra pasta e as séries não estiverem em `C:\Séries`, crie um `.env` ao lado dele com `SERIES_PASTA=...`. **Não envie o `.exe` ao Git.**

## Observações

- Nada fica fixo no código: nomes de séries e grupos ficam no banco.
- Arquivos de vídeo e legenda não vão para o Git (o `.gitignore` ignora `.exe`, `.env`, `build` e `dist`).

## Aba "Legendas" (proximos episodios)

Para cada serie dos grupos, procura no Legendas.net as legendas dos episodios **seguintes ao ultimo visto**, sem digitar nome, temporada ou episodio. O "ultimo visto" vem de (vale o maior): tabela `ultimos_vistos` (Manutenção > Últimos vistos, formato `Serie = S05E10`), da tabela `assistidas` (atualizada sozinha ao marcar **Assistida**) e, se nao houver nada, e estimado pelo primeiro episodio que ainda esta nas pastas.

Séries com status diferente de "acompanhando" não entram na busca. O último visto também pode ser informado em **Manutenção > Últimos vistos**.

**Legendas automáticas**: marque *Baixar legendas automaticamente* (ou em Manutenção > Automações). Com o monitor da aba Padronizar ligado, a cada N minutos (padrão 30) o programa procura e baixa a legenda dos episódios que estão na pasta sem legenda (até 10 consultas por rodada; um episódio que ainda não tem legenda só é tentado de novo após 6 h). *Baixar legendas faltando agora* faz uma rodada na hora. **SubDL como segunda fonte**: com `SUBDL_API_KEY` no `.env`, quando o Legendas.net não tem a legenda do episódio o programa procura no SubDL (busca interativa, legendas automáticas e botão da aba Qualidade). A fonte aparece na mensagem e, na busca, como `[SubDL]` na coluna Situação. Só com o SubDL (sem `LEGENDAS_EMAIL`/`LEGENDAS_SENHA`) as legendas automáticas e a aba Qualidade também funcionam. Chave grátis: 2.000 requisições por dia.

**Ajustar sincronia...** escolhe um `.srt` e soma/subtrai segundos de todas as falas (a cópia original vai para `_Organizador\backups_legendas`).

*Buscar legendas dos proximos episodios* lista cada legenda encontrada (serie, episodio, versao, situacao: video SEM legenda / sem o video ainda). Selecione e use *Baixar selecionadas*: grava a `.srt` ao lado do video (a antiga, se existir, vai para `_Organizador\backups_legendas`); sem o video, nada e baixado. Episódios que **ainda vão ser lançados** não são buscados: o programa usa o calendário do TMDB (e o reconsulta uma vez se estiver velho); a linha da série mostra "SxxEyy ainda não foi lançado". Sem `TMDB_API_KEY` ou sem calendário da série, busca como antes. Requer `LEGENDAS_EMAIL` e `LEGENDAS_SENHA` no `.env` (o mesmo de `C:\Projetos\.env`). Usa so a biblioteca padrao (`legendas_serie.py`). Limite da API: busca 30/min (o programa espera ~2 s entre consultas); erros ficam em `_Organizador\legendas_erros.log`.

<!-- AUTO:INICIO (gerado por atualizar_git.ps1 - nao edite entre os marcadores) -->
## Estrutura do repositorio (gerada automaticamente)

- Pasta: `padronizar-series`
- Repositorio: falecompj/projetos-padronizar-series
- Arquivos versionados: 30
- Por tipo: .py (17), .ps1 (5), .spec (2), .example (1), .gitignore (1), .ico (1), .json (1), .md (1)

### Variaveis de ambiente (.env - apenas os nomes)

- `TMDB_API_KEY`
- `TMDB_READ_TOKEN`
- `JELLYFIN_URL`
- `JELLYFIN_API_KEY`
- `JELLYFIN_USUARIO`
- `JELLYFIN_USUARIO_ESPOSA`
- `TMDB_PAIS`
- `TELEGRAM_BOT_TOKEN`
- `TELEGRAM_CHAT_ID`
- `TELEGRAM_COMANDOS`
- `TELEGRAM_PROXY`
- `EMAIL_SMTP_HOST`
- `EMAIL_SMTP_PORT`
- `EMAIL_SEGURANCA`
- `EMAIL_USUARIO`
- `EMAIL_SENHA`
- `EMAIL_REMETENTE`
- `EMAIL_DESTINO`
- `BACKUP_PASTA`
- `PAINEL_HTML`
- `CALENDARIO_ICS`

### Arquivos na raiz da pasta

- `.env.example`
- `agente.ps1`
- `bot.ps1`
- `controle_agente.py`
- `ControleSeries.spec`
- `gerar_exes.ps1`
- `icone.ico`
- `legendas_busca.py`
- `legendas_client.py`
- `legendas_serie.py`
- `mover_para_projetos.ps1`
- `padronizar_avisos.py`
- `padronizar_bot.py`
- `padronizar_cores.py`
- `padronizar_db.py`
- `padronizar_extras.py`
- `padronizar_nomes_gui.py`
- `padronizar_painel.py`
- `padronizar_telas.py`
- `padronizar_tema.py`
- `padronizar_trakt.py`
- `padronizar_ui.py`
- `PadronizarSeries.spec`
- `reiniciar_controle_series.ps1`
- `requirements.txt`
- `teclado_baixo.json`
- `teclado_baixo.py`
- `tema_pj.py`
<!-- AUTO:FIM -->

## Jellyfin na aba "Para assistir"

O programa guarda no banco uma copia do que o Jellyfin sabe (tabelas `jf_*`; e so cache, nao entra no "Importar dados").
Atualiza sozinha a cada 10 minutos ao abrir/atualizar a aba, e sempre que voce clica em "Sincronizar com o Jellyfin".
Precisa de `JELLYFIN_URL`, `JELLYFIN_API_KEY` e `JELLYFIN_USUARIO` no `.env`.

Em cada cartao:
- **Poster** da serie (baixado uma vez para `_Organizador\posters`; so PNG, que o Tkinter le sem biblioteca extra).
- **Coracao** antes do nome = favorita no Jellyfin; ano, situacao (em exibicao/encerrada) e nota.
- **Parou em N min de M** = episodio comecado e nao terminado; marque "So em andamento" para listar so esses.
- **visto Nx** = o Jellyfin contou mais de uma reproducao.
- **! Jellyfin ainda nao indexou este episodio** = o arquivo esta na pasta e o Jellyfin nao o conhece (rode a atualizacao da biblioteca).
- **Jellyfin: legenda pt...** / **nao encontrada** = as faixas de legenda que o Jellyfin enxerga.
- No "PROXIMO A ASSISTIR": **Proximo a sair: S05E07 em 20/12**. Essas estreias tambem completam o calendario (TMDB) das series que nao tem "proximo" la.

Em "Assistidos", episodios marcados pela sincronizacao ganham a **data real** em que foram vistos (a do Jellyfin); as linhas antigas com data
posterior a real tambem sao corrigidas. Durante a varredura da biblioteca a barra de mensagem mostra "Jellyfin atualizando a biblioteca: N%".

## Listar links dos episodios (Para assistir > "Listar links...")

Abre uma janela com o link publico (legendas.net, a mesma "URL do episodio" da aba Buscar legenda) de cada episodio:
- **Para assistir**: o que ja esta na pasta com video pronto.
- **Atrasado**: ja saiu (calendario TMDB) e nao esta na pasta nem foi visto - os buracos no meio da pasta e o que saiu depois do ultimo que voce tem/viu.
- **Futuro**: ainda vai sair (proximo episodio do TMDB e as estreias que o Jellyfin conhece), com a data.

Marque/desmarque os tres filtros e use "Buscar" para uma serie. Botoes: **Copiar lista** (`Serie S05E06 (Atrasado) - link`), **Copiar so os links**,
**Salvar em arquivo...** (.txt ou .csv para o Excel) e **Abrir no navegador** (ou duplo clique). Sem nada selecionado, vale tudo o que o filtro mostra.
Nao usa internet: le o calendario e o codigo TMDB ja guardados; para uma serie sem link, abra a aba Series e atualize o calendario.
Series pausadas/abandonadas/finalizadas (aba Series) so aparecem em "Para assistir".

## Cores (daltonismo)

Todas as cores ficam em `padronizar_cores.py`: **azul** = ok / baixada / proximo a assistir, **laranja em negrito** = alerta / erro / novo / pendente,
cinza = inativo. O verde foi removido (confunde com laranja/vermelho). Nenhuma informacao depende so da cor: sempre ha texto
(`erro:`, `baixada:`, `>> PROXIMO A ASSISTIR`, coluna Status) ou negrito junto. Para trocar uma cor, edite so esse arquivo.

## Manutencao > Ultimos vistos

A tabela le o banco (`ultimos_vistos`) **e** o historico de "Assistida": vale o maior dos dois, igual as abas Series e Legendas.
Situacao: **Informado** (digitado ali), **Pelo historico de assistidos** (veio das marcacoes) ou **Nao informado** (laranja, negrito).
Series que so existem no historico tambem aparecem. **Gravar valores do historico** fixa na tabela tudo o que hoje so vem do historico (com backup).
Nas estatisticas, nomes que so diferem em maiusculas ("NCIS New York" / "Ncis New York") contam como a mesma serie.


## Avisos, resumo, backup, painel, streaming e agente (Manutencao > Avisos)

Opcoes na aba **Avisos**; chaves e caminhos ficam no `.env` (modelo em `.env.example`).

- **Telegram**: avisa episodio pronto para assistir, episodio que saiu, estreia hoje/amanha e legenda baixada. Cada item e avisado uma unica vez
  (tabela `avisos`). Ao ligar pela 1a vez, o que ja existe vira "conhecido" (sem inundar o celular). Crie o bot no @BotFather, mande /start
  e use **Descobrir meu chat id**. **Testar Telegram** confirma.
- **Bot como controle de series** (comandos no Telegram, sem videos): so o chat de `TELEGRAM_CHAT_ID` e atendido. Quem atende e a janela
  (enquanto aberta), o agente em modo `--agente --loop 15` (com a janela fechada) ou, **o mais rapido**, o **bot dedicado** (`.\bot.ps1 iniciar`:
  processo oculto `--bot`, sem janela, resposta em ~1 s mesmo com a janela fechada e durante as rodadas do agente). So um programa le o bot por
  vez: com o bot dedicado rodando, a janela e o agente nao leem o Telegram, e a janela atualiza as abas quando o bot marca algo. Todos usam
  espera longa no Telegram (a mensagem e atendida assim que chega) e guardam a leitura das pastas em cache (90 s; 10 min + renovacao a cada
  minuto no bot dedicado). Com o agente rodando so a cada 15 min (tarefa agendada simples, sem `--loop`), o bot responde nesse ritmo: use o
  bot dedicado. `.\bot.ps1`: menu | `iniciar` | `parar` | `reiniciar` | `status` | `log` | `frente` (nesta janela, para ver erros) |
  `atalho`/`sematalho` (inicia no login pela pasta Inicializar, sem tarefa agendada) | `-Exe` usa o ControleSeries.exe. Log: `_Organizador\bot.log`
  (cada comando mostra o tempo de resposta em ms). Desligar os comandos: `TELEGRAM_COMANDOS=nao` no `.env`.
  `/assistir`, `/serie nome`, `/visto nome` (proximo episodio) ou `/visto nome S02E05`, `/ate nome S02E05` (se for anterior, volta a marcacao),
  `/temporada nome 2`, `/desfazer` (desfaz a ultima marcacao), `/semana`, `/stats`, `/add nome` ou `/add <id ou link do TMDB> [esposa] [streaming] [visto]`,
  `/ajuda`. **Botoes e menu**: `/menu` (ou `/start`) mostra botoes sob a mensagem (nao ha teclado fixo); em `/assistir` cada serie e um botao (ficha > *Marcar SxxEyy como visto*, *Abrir no TMDB*); mandar so o nome da serie procura nas suas;
  se nao achar, o botao *Procurar no TMDB e adicionar* lista os resultados e pergunta o grupo (Eu / Eu e Esposa, com ou sem streaming).
  Marcar = ter visto tudo ate o episodio (mesma regra de "Marcar visto (streaming)"), entra nas estatisticas como `(streaming)`.
  Comandos que gravam e chegam com mais de 6 h (programa desligado) sao ignorados.
- **Pasta da serie some sozinha** quando o ultimo episodio dela e marcado como assistido: se nao sobrou nenhum video na pasta, ela inteira (imagens, .nfo, legendas soltas, qualquer arquivo) vai para a Lixeira. Se ainda houver um video, a pasta fica.
- **Resumo semanal** (Telegram e/ou e-mail): dia e hora a escolher; ao ligar nao envia na hora.
- **Backup automatico** do banco, 1 por dia, em `BACKUP_PASTA` (ex.: Meu Drive), mantendo as N mais novas.
- **Painel e calendario**: `painel.html` (abre bem no celular) e `estreias.ics` (Google Agenda > Importar). Tambem em Series > *Exportar calendario (.ics)*.
- **Jellyfin**: ao marcar "Assistida" aqui, marca como visto la (usuario e, no grupo "Eu e Esposa", tambem a esposa).
- **Onde assistir**: provedores de streaming (TMDB/JustWatch, pais em `TMDB_PAIS`), na coluna da aba Series e no cartao "Proximo a assistir".
- **Qualidade**: aba Qualidade mostra tambem arquivos de qualidade baixa (360p/480p/DVDRip/CAM ou muito pequenos; so aviso) e quanto
  espaco da para liberar (duplicados + ja vistos), com botao que seleciona tudo isso.
- **Agente sem janela**: **Instalar agente** cria a tarefa `ControleSeriesAgente` (a cada 15 min, `--agente`). Com a janela aberta ele nao faz nada
  (a janela roda as mesmas rotinas a cada 10 min). Log em `_Organizador\agente.log`. Instale em um unico PC, para nao duplicar avisos.
