# mover_para_projetos.ps1 - rode UMA vez, de dentro de C:\Projetos\padronizar-series.
# Move o que sobrou do programa em C:\Series para ca (nada e apagado; originais duplicados vao para backups\originais_<data>).
# NAO mexe nas series (Eu, Eu e Esposa) nem na configuracao/logs (C:\Series\_Organizador\*.txt, *.csv).
# Depois acrescenta SERIES_PASTA=C:\Series em C:\Projetos\.env (com backup do .env), se ainda nao existir.
# Use -Simular para so mostrar o que seria feito.
param([switch]$Simular)

$projeto = $PSScriptRoot
$series  = 'C:\S' + [char]0x00E9 + 'ries'
$stamp   = Get-Date -Format 'yyyyMMdd_HHmmss'
$bk      = Join-Path $projeto "backups\originais_$stamp"
$org     = Join-Path $series '_Organizador'

function Mover($de, $para) {
    if (-not (Test-Path -LiteralPath $de)) { return }
    Write-Host "  $de  ->  $para"
    if ($Simular) { return }
    New-Item -ItemType Directory -Force -Path (Split-Path $para -Parent) | Out-Null
    Move-Item -LiteralPath $de -Destination $para -Force
}

Write-Host "Projeto: $projeto" -ForegroundColor Cyan
# arquivos do programa que existem nos dois lugares: o original vai para o backup
foreach ($n in 'padronizar_nomes_gui.py', 'gerar_exes.ps1', 'icone.ico') { Mover (Join-Path $series $n) (Join-Path $bk $n) }
# versoes antigas do programa
if (Test-Path -LiteralPath (Join-Path $org 'backups')) {
    foreach ($f in Get-ChildItem -LiteralPath (Join-Path $org 'backups') -File) { Mover $f.FullName (Join-Path $projeto "backups\$($f.Name)") }
}
# temporarios do PyInstaller (podem ser gerados de novo)
foreach ($n in 'build', 'dist') { Mover (Join-Path $org $n) (Join-Path $bk "_Organizador_$n") }

# .env unico de C:\Projetos
$envArq = 'C:\Projetos\.env'
$linha  = "SERIES_PASTA=$series"
$tem = (Test-Path -LiteralPath $envArq) -and (Select-String -LiteralPath $envArq -Pattern '^\s*SERIES_PASTA\s*=' -Quiet)
if (-not $tem) {
    Write-Host "  .env: acrescentar  $linha" 
    if (-not $Simular) {
        if (Test-Path -LiteralPath $envArq) { Copy-Item -LiteralPath $envArq -Destination "$envArq.bak_$stamp" }
        Add-Content -LiteralPath $envArq -Value ("`r`n# padronizar-series: pasta das series`r`n" + $linha) -Encoding UTF8
    }
}
Write-Host 'Pronto.' -ForegroundColor Green
