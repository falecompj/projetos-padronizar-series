# Padronizar séries

Organiza as séries baixadas e controla o que já foi assistido, numa janela (Tkinter). Usa só a biblioteca padrão do Python.

## O que tem aqui

| Arquivo | Para quê |
|---|---|
| `padronizar_nomes_gui.py` | Programa (duas abas: **Padronizar** e **Para assistir**) |
| `icone.ico` | Ícone da janela e do `.exe` |

O programa **não fica na pasta das séries**: ele trabalha em `C:\Séries` (ou na pasta definida em `SERIES_PASTA`). Configurações, log e backups ficam em `C:\Projetos\padronizar-series\_Organizador` (pasta fora do Git; mude com `ORGANIZADOR_PASTA` no `.env`). Na primeira abertura o programa move para lá o que ainda estiver em `C:\Séries\_Organizador`.

## Aba Padronizar

- Lê a pasta a cada atualização e renomeia para `Nome da Serie SxxEyy.ext` (vídeo e legenda).
- Move para `<Grupo>\<Série>\episódio`, onde o grupo vem de `padronizar_grupos.txt` (`Série = Grupo`, ex.: `Eu` e `Eu e Esposa`). A subpasta por série é para o Jellyfin agrupar os episódios.
- Não mexe em arquivo que ainda está sendo baixado (tamanho mudando, alterado há pouco, arquivo `.part` ao lado, em uso por outro programa).
- Série nova, sem grupo, é registrada comentada no `padronizar_grupos.txt` para você escolher o grupo.
- Tem monitoramento automático da pasta, **Desfazer último lote** (usa o `renomeacao_log.csv`) e edição das configurações com `.bak` do arquivo anterior.

## Aba Para assistir

- Um cartão por episódio, só com **série, temporada e episódio**, lendo as pastas dos grupos. Há busca por nome e **Atualizar**; a lista também atualiza ao abrir a aba.
- No topo: os totais de episódios por grupo (`Eu: N | Eu e Esposa: N | Total: N`).
- Ao marcar **Assistida**, o vídeo e a legenda do episódio são removidos e a lista é atualizada. A pasta da série some se ficar vazia; a pasta do grupo nunca é apagada.
- **Enviar para a Lixeira** (ligado por padrão) e **Perguntar antes de apagar** (ligado por padrão). Sem a Lixeira a exclusão é definitiva. Se o vídeo for maior que o limite da Lixeira, o Windows apaga direto.
- Episódio em download aparece como "Baixando" e não pode ser marcado.
- Cada remoção fica em `_Organizador\assistidas_log.csv`.

## Pasta das séries

O programa procura a pasta nesta ordem:

1. argumento: `python padronizar_nomes_gui.py D:\MinhasSeries`;
2. variável `SERIES_PASTA` (ambiente ou `.env`: ao lado do programa ou em `C:\Projetos\.env`);
3. `C:\Séries`, se existir;
4. a própria pasta do programa.

## Uso

```powershell
python padronizar_nomes_gui.py
```

## Gerar o executável

Pelo `gerar_exes.ps1` da raiz de `C:\Projetos`:

```powershell
.\gerar_exes.ps1 -Somente PadronizarSeries
```

Gera `dist\PadronizarSeries.exe` e, por padrão, move para `C:\Automações` (a versão anterior vai para `_antigos`). O programa não usa senhas; se o `.exe` ficar em outra pasta e as séries não estiverem em `C:\Séries`, crie um `.env` ao lado dele com `SERIES_PASTA=...`. **Não envie o `.exe` ao Git.**

## Observações

- Nada fica fixo no código: nomes de séries e grupos ficam nos arquivos de configuração.
- Arquivos de vídeo e legenda não vão para o Git (o `.gitignore` ignora `.exe`, `.env`, `build` e `dist`).

## Aba "Legendas" (proximos episodios)

Para cada serie dos grupos, procura no Legendas.net as legendas dos episodios **seguintes ao ultimo visto**, sem digitar nome, temporada ou episodio. O "ultimo visto" vem de (vale o maior): `_Organizador\ultimos_vistos.txt` (botao *Informar ultimos vistos*, formato `Serie = S05E10`), do `assistidas_log.csv` (atualizado sozinho ao marcar **Assistida**) e, se nao houver nada, e estimado pelo primeiro episodio que ainda esta nas pastas.

*Buscar legendas dos proximos episodios* lista cada legenda encontrada (serie, episodio, versao, situacao: video SEM legenda / sem o video ainda). Selecione e use *Baixar selecionadas*: grava a `.srt` ao lado do video (a antiga, se existir, vai para `_Organizador\backups_legendas`); sem o video, nada e baixado. Requer `LEGENDAS_EMAIL` e `LEGENDAS_SENHA` no `.env` (o mesmo de `C:\Projetos\.env`). Usa so a biblioteca padrao (`legendas_serie.py`). Limite da API: busca 30/min (o programa espera ~2 s entre consultas); erros ficam em `_Organizador\legendas_erros.log`.

<!-- AUTO:INICIO (gerado por atualizar_git.ps1 - nao edite entre os marcadores) -->
## Estrutura do repositorio (gerada automaticamente)

- Pasta: `padronizar-series`
- Repositorio: falecompj/projetos-padronizar-series
- Arquivos versionados: 41
- Por tipo: .bak (29), .ps1 (4), .py (3), .ico (2), .gitignore (1), .md (1), .spec (1)

### Executaveis (gerar_exes.ps1)

| Executavel | Script | Tipo |
|---|---|---|
| PadronizarSeries.exe | `padronizar_nomes_gui.py` | janela (GUI) |

### Arquivos na raiz da pasta

- `gerar_exes.ps1`
- `icone.ico`
- `legendas_serie.py`
- `mover_para_projetos.ps1`
- `padronizar_nomes_gui.py`
- `PadronizarSeries.spec`

### Subpastas

- `backups/` (33 arquivo(s))
<!-- AUTO:FIM -->
