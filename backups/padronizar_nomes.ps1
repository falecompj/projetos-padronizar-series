# Padroniza nomes ("Nome da Serie SxxEyy.ext") e organiza em pastas por grupo: <Grupo>\
# Dinamico: a cada execucao le a pasta e trata qualquer arquivo novo que estiver na raiz.
# Configuracao fora do codigo:
#   padronizar_grupos.txt    -> Serie = Grupo   (define a pasta de destino)
#   padronizar_excecoes.txt  -> chave = Nome Correto (so se a regra automatica errar o nome)
#
# Uso (PowerShell, dentro da pasta):
#   .\padronizar_nomes.ps1                    -> simula
#   .\padronizar_nomes.ps1 -Aplicar           -> renomeia/move e registra no log
#   .\padronizar_nomes.ps1 -Aplicar -Monitorar [-Intervalo 30]   -> vigia a pasta (padrao 60 s)
#   .\padronizar_nomes.ps1 -Desfazer          -> volta nomes e locais originais pelo log
param(
    [switch]$Aplicar,
    [switch]$Monitorar,
    [int]$Intervalo = 60,
    [switch]$Desfazer
)

$pasta     = $PSScriptRoot
$log       = Join-Path $pasta 'renomeacao_log.csv'
$arqExc    = Join-Path $pasta 'padronizar_excecoes.txt'
$arqGrupos = Join-Path $pasta 'padronizar_grupos.txt'
$extensoes = '.mkv','.mp4','.avi','.srt','.ass','.sub','.idx'
$minusculas = 'a','an','and','as','at','but','by','de','do','da','das','dos','e','for','in','of','on','or','the','to','with'

if (-not (Test-Path -LiteralPath $arqExc)) {
    @(
        '# chave (minusculas, sem pontos) = Nome correto. Linhas com # sao comentarios.',
        '# Use apenas para casos que a regra automatica nao acerta.',
        '# exemplo de formato: nome da serie em minusculas = Nome Correto'
    ) | Set-Content -LiteralPath $arqExc -Encoding UTF8
}
if (-not (Test-Path -LiteralPath $arqGrupos)) {
    @(
        '# Em qual grupo (pasta) cada serie fica. Formato:  Nome da Serie = Grupo',
        '# Serie fora desta lista nao e movida (fica na raiz) e o script avisa.'
    ) | Set-Content -LiteralPath $arqGrupos -Encoding UTF8
}

function Read-Config([string]$arq) {
    $h = @{}
    Get-Content -LiteralPath $arq -Encoding UTF8 | ForEach-Object {
        if ($_ -match '^\s*([^#=][^=]*?)\s*=\s*(.+?)\s*$') { $h[$Matches[1].ToLower()] = $Matches[2] }
    }
    $h
}

function Format-Serie([string]$bruto, $exc) {
    $t = ($bruto -replace '[._]', ' ' -replace '\s+', ' ').Trim()
    $chave = $t.ToLower()
    if ($exc.ContainsKey($chave)) { return $exc[$chave] }

    $tok = $t -split ' '
    $out = New-Object System.Collections.Generic.List[string]
    $i = 0
    while ($i -lt $tok.Count) {
        # sequencia de letras soltas (ex.: "a b c") vira sigla com pontos: A.B.C.
        if ($tok[$i] -match '^[A-Za-z]$') {
            $j = $i; $sigla = ''
            while ($j -lt $tok.Count -and $tok[$j] -match '^[A-Za-z]$') { $sigla += $tok[$j].ToUpper() + '.'; $j++ }
            if ($j - $i -ge 2) { $out.Add($sigla) } else { $out.Add($tok[$i].ToUpper()) }
            $i = $j; continue
        }
        $w = $tok[$i]
        if ($i -gt 0 -and $minusculas -contains $w.ToLower()) {
            $out.Add($w.ToLower())
        } elseif ($w -cmatch '^[A-Z]{2,5}$') {
            $out.Add($w)                                   # sigla ja em maiusculas (ex.: ABC)
        } else {
            $out.Add($w.Substring(0,1).ToUpper() + $w.Substring(1).ToLower())
        }
        $i++
    }
    ($out -join ' ')
}

function Test-EmUso([string]$caminho) {
    try { $f = [IO.File]::Open($caminho, 'Open', 'ReadWrite', 'None'); $f.Close(); $false } catch { $true }
}

function Get-NomeSeguro([string]$s) {
    foreach ($c in [IO.Path]::GetInvalidFileNameChars()) { $s = $s.Replace([string]$c, '') }
    $s.TrimEnd('.', ' ')    # Windows nao aceita pasta terminando em ponto/espaco
}

function Invoke-Padronizacao {
    $exc      = Read-Config $arqExc
    $grupos   = Read-Config $arqGrupos
    $mapa     = @()
    $semGrupo = @{}

    Get-ChildItem -LiteralPath $pasta -File | Where-Object {
        $extensoes -contains $_.Extension.ToLower() -and -not $_.Name.StartsWith('.')
    } | ForEach-Object {
        # ignora lixo depois do episodio (1080p, WEB, release group, [site])
        if ($_.BaseName -match '^(.*?)[ ._-]+[sS](\d{1,2})[eE](\d{2,3})(?:[ ._\[(-].*)?$') {
            $serie = Format-Serie $Matches[1] $exc
            $novo  = '{0} S{1:D2}E{2:D2}{3}' -f $serie, [int]$Matches[2], [int]$Matches[3], $_.Extension.ToLower()
            $grupo = $grupos[$serie.ToLower()]
            if ($grupo) {
                $rel = Join-Path (Get-NomeSeguro $grupo) $novo
            } else {
                $rel = $novo
                $semGrupo[$serie] = $true
            }
            if ($rel -cne $_.Name) { $mapa += [pscustomobject]@{ Original = $_.Name; Novo = $rel } }
        }
    }

    foreach ($s in $semGrupo.Keys) { "SEM GRUPO em padronizar_grupos.txt (nao movida): $s" }

    foreach ($m in $mapa) {
        $origem  = Join-Path $pasta $m.Original
        $destino = Join-Path $pasta $m.Novo
        $mesmaPasta = ((Split-Path $destino -Parent) -eq $pasta)
        if ((Test-Path -LiteralPath $destino) -and -not ($mesmaPasta -and $m.Original -ieq $m.Novo)) {
            "CONFLITO (ja existe), ignorado: $($m.Original) -> $($m.Novo)"; continue
        }
        if (Test-EmUso $origem) { "EM USO/baixando, fica para a proxima: $($m.Original)"; continue }
        "$($m.Original)  ->  $($m.Novo)"
        if ($Aplicar) {
            [pscustomobject]@{ Data = (Get-Date -Format 's'); Original = $m.Original; Novo = $m.Novo } |
                Export-Csv $log -NoTypeInformation -Append -Encoding UTF8   # backup dos nomes/locais originais
            $dirDestino = Split-Path $destino -Parent
            if (-not (Test-Path -LiteralPath $dirDestino)) { New-Item -ItemType Directory -Path $dirDestino | Out-Null }
            if ($mesmaPasta) {
                $tmp = "$($m.Novo).tmp"                                     # troca so de maiuscula/minuscula
                Rename-Item -LiteralPath $origem -NewName $tmp
                Rename-Item -LiteralPath (Join-Path $pasta $tmp) -NewName $m.Novo
            } else {
                Move-Item -LiteralPath $origem -Destination $destino
            }
        }
    }
    if (-not $mapa.Count -and -not $semGrupo.Count) { "Nada novo para padronizar." }
}

if ($Desfazer) {
    if (-not (Test-Path -LiteralPath $log)) { "Sem log para desfazer."; return }
    $itens = @(Import-Csv $log); [array]::Reverse($itens)
    foreach ($m in $itens) {
        $atual = Join-Path $pasta $m.Novo
        if (Test-Path -LiteralPath $atual) {
            Move-Item -LiteralPath $atual -Destination (Join-Path $pasta $m.Original)
            "$($m.Novo) -> $($m.Original)"
        }
    }
    Move-Item -LiteralPath $log -Destination ($log -replace '\.csv$', ('_desfeito_{0:yyyyMMdd_HHmmss}.csv' -f (Get-Date)))
    return
}

if ($Monitorar) {
    "Monitorando '$pasta' a cada $Intervalo s. Ctrl+C para parar."
    while ($true) {
        $r = Invoke-Padronizacao
        if ($r -notmatch '^Nada novo') { $r }
        Start-Sleep -Seconds $Intervalo
    }
} else {
    Invoke-Padronizacao
}
