# gerar_exes.ps1 (C:\Projetos\controle-series) - gera o .exe (PyInstaller) do Controle de Series e, se quiser, move para C:\Automacoes.
# Mesmo padrao do gerar_exes.ps1 de C:\Projetos.
#
# Uso (na pasta do projeto, C:\Projetos\controle-series):
#   .\gerar_exes.ps1                                  -> pergunta 32 ou 64 bits e gera
#   .\gerar_exes.ps1 -Todos                           -> gera sem perguntar (64 bits)
#   (PADRAO: depois de gerar, MOVE o .exe para C:\Automacoes; a versao antiga vai para _antigos. Use -NaoMover para so gerar)
#   .\gerar_exes.ps1 -Todos -NaoMover                 -> gera e deixa o .exe em dist (nao move)
#   ... -Bits 32 | -Bits 64                           -> 32 ou 64 bits (sem o parametro: 64; so pergunta ao rodar sem nenhum parametro); 32 usa py -3-32 e grava em dist32
#   .\gerar_exes.ps1 -SoMover                         -> nao gera nada: so move o .exe que ja esta em dist
#   ... -Python py,-3.12-32                           -> usa outro Python (padrao com -Bits 32: py -3-32)
#   ... -Destino D:\Automacoes                        -> outra pasta de destino (padrao: C:\Automacoes)
#   ... -Simular                                      -> com -SoMover: so mostra o que seria movido
#
# O programa nao usa senhas. Onde estao as series: variavel SERIES_PASTA (.env ao lado do .exe ou do projeto, ou C:\Projetos\.env);
#   sem ela, o .exe abre C:\Series. Arquivos do PyInstaller (build, dist, .spec) ficam nesta pasta (ignorados pelo Git).
param(
    [switch]$Todos,
    [switch]$NaoMover,
    [switch]$SoMover,
    [switch]$Simular,
    [ValidateSet('','32','64')][string]$Bits = '',
    [string]$Destino = ("C:\Automa{0}{1}es" -f [char]0x00E7, [char]0x00F5),
    [string[]]$Python = @('python')
)

$raiz = $PSScriptRoot
$Mover = -not $NaoMover
if (-not $Bits) {
    if ($Todos -or $SoMover) { $Bits = '64' }
    else {
        $resp = (Read-Host 'Gerar em 32 ou 64 bits? [32/64, ENTER = 64]').Trim()
        if ($resp -eq '32') { $Bits = '32' } else { $Bits = '64' }
    }
}
$Bits32 = ($Bits -eq '32')
$distNome = if ($Bits32) { 'dist32' } else { 'dist' }
$buildNome = if ($Bits32) { 'build32' } else { 'build' }
if ($Bits32 -and -not $PSBoundParameters.ContainsKey('Python')) { $Python = @('py', '-3-32') }
$tmp = $raiz

# nome do exe | script | janela (sem console) | opcoes extras do PyInstaller
$item = @{ Nome = 'ControleSeries'; Script = 'padronizar_nomes_gui.py'; Janela = $true; Extra = @('--hidden-import', 'padronizar_db', '--hidden-import', 'padronizar_telas', '--hidden-import', 'padronizar_extras', '--hidden-import', 'padronizar_painel', '--hidden-import', 'padronizar_avisos', '--hidden-import', 'padronizar_trakt', '--hidden-import', 'controle_agente', '--hidden-import', 'padronizar_cores', '--hidden-import', 'padronizar_ui', '--hidden-import', 'legendas_serie', '--hidden-import', 'legendas_busca', '--hidden-import', 'legendas_client', '--hidden-import', 'requests') }

function Registrar([string]$msg, [string]$cor = 'Gray') {
    Write-Host $msg -ForegroundColor $cor
    if (-not $Simular -and $script:log) { Add-Content -LiteralPath $script:log -Value ("{0}  {1}" -f (Get-Date -Format 'yyyy-MM-dd HH:mm:ss'), $msg) -Encoding UTF8 }
}

function Gerar {
    $i = $item
    Write-Host ''
    Write-Host "=== $($i.Nome)  ($($i.Script)) ===" -ForegroundColor Cyan
    $script1 = Join-Path $raiz $i.Script
    if (-not (Test-Path -LiteralPath $script1)) { Write-Host "FALHOU: $($i.Script) nao existe em $raiz" -ForegroundColor Red; return $false }
    $icone = Join-Path $raiz 'icone.ico'
    $temIcone = Test-Path -LiteralPath $icone
    if (-not $temIcone) { Write-Host "AVISO: $icone nao encontrado; o .exe sai sem icone." -ForegroundColor Yellow }
    New-Item -ItemType Directory -Force -Path $tmp | Out-Null
    Push-Location -LiteralPath $raiz
    try {
        $pargs = @('-m', 'PyInstaller', '--noconfirm', '--onefile', '--name', $i.Nome,
                   '--distpath', (Join-Path $tmp $distNome), '--workpath', (Join-Path $tmp $buildNome), '--specpath', (Join-Path $tmp $buildNome))
        if ($temIcone) { $pargs += @('--icon', $icone, '--add-data', "$icone;.") }
        if ($i.Janela) { $pargs += '--windowed' }
        $pargs += $i.Extra
        $pargs += $script1
        $exe0 = $Python[0]
        $pre = @(); if ($Python.Count -gt 1) { $pre = $Python[1..($Python.Count - 1)] }
        & $exe0 @pre @pargs
        if ($LASTEXITCODE -ne 0) { Write-Host "FALHOU: $($i.Nome)" -ForegroundColor Red; return $false }
        Write-Host ("OK: {0}\{1}\{2}.exe" -f $tmp, $distNome, $i.Nome) -ForegroundColor Green
        return $true
    } finally { Pop-Location }
}

function PrepararDestino {
    $script:destinoCompleto = [System.IO.Path]::GetFullPath($Destino).TrimEnd('\')
    $script:stamp = Get-Date -Format 'yyyyMMdd_HHmmss'
    $script:log = Join-Path $script:destinoCompleto 'gerar_exes_series.log'
    if (-not $Simular) {
        foreach ($d in @($script:destinoCompleto, (Join-Path $script:destinoCompleto '_antigos'))) {
            if (-not (Test-Path -LiteralPath $d)) { New-Item -ItemType Directory -Path $d | Out-Null }
        }
    }
}

function MoverExe {
    $i = $item
    $exe = Join-Path $tmp ("{0}\{1}.exe" -f $distNome, $i.Nome)
    if (-not (Test-Path -LiteralPath $exe)) { Write-Host "  (sem .exe em $distNome para $($i.Nome); pulado)" -ForegroundColor Yellow; return }
    $alvo = Join-Path $script:destinoCompleto "$($i.Nome).exe"
    if ($Simular) {
        $obs = if (Test-Path -LiteralPath $alvo) { '  [ja existe: o antigo iria para _antigos]' } else { '' }
        Write-Host "  $exe  ->  $alvo$obs"
        return
    }
    try {
        if (Test-Path -LiteralPath $alvo) {
            $antigo = '{0}_{1}.exe' -f $i.Nome, $script:stamp
            Move-Item -LiteralPath $alvo -Destination (Join-Path $script:destinoCompleto "_antigos\$antigo") -Force
            Registrar "Versao anterior guardada em _antigos\$antigo" 'DarkYellow'
        }
        Move-Item -LiteralPath $exe -Destination $alvo -Force
        Registrar "Movido: $exe  ->  $alvo" 'Green'
    } catch { Registrar "FALHOU ao mover $($i.Nome): $($_.Exception.Message)" 'Red' }
}

$gerou = $true
if (-not $SoMover) { $gerou = Gerar }
if ($gerou -and ($Mover -or $SoMover)) {
    PrepararDestino
    Write-Host ''
    Write-Host "Movendo para $script:destinoCompleto" -ForegroundColor Cyan
    MoverExe
}
