#Requires -Version 5.1
<#
  reiniciar_controle_series.ps1 - Para o Controle de series (janela) e o agente (tarefa agendada / --agente) e abre a janela de novo.
  Use depois de atualizar os arquivos .py, para o programa carregar a versao nova.

  Uso:   .\reiniciar_controle_series.ps1              para tudo e reabre a janela
         .\reiniciar_controle_series.ps1 -SemAbrir    so para (nao reabre)
         .\reiniciar_controle_series.ps1 -RodarAgente tambem dispara a tarefa do agente agora

  Nao mexe no bot dedicado (use .\bot.ps1 reiniciar para ele). Nao altera nenhum arquivo do projeto. Apaga so o gui_ativa.txt (marca de "janela aberta"), que fica velho quando a janela e fechada a forca.
#>
param([switch]$SemAbrir, [switch]$RodarAgente)
$ErrorActionPreference = 'Continue'
$Base = if ($PSScriptRoot) { $PSScriptRoot } else { (Get-Location).Path }
$Tarefa = 'ControleSeriesAgente'

# Simbolos + cores (nao depender so de verde/vermelho)
function Ok($m)   { Write-Host " [OK]   $m" -ForegroundColor Cyan }
function Err($m)  { Write-Host " [ERRO] $m" -ForegroundColor Magenta }
function Warn($m) { Write-Host " [!]    $m" -ForegroundColor Yellow }
function Info($m) { Write-Host " [i]    $m" -ForegroundColor Gray }

Write-Host ''
Write-Host ' Reiniciar Controle de series' -ForegroundColor Cyan

# 1) Tarefa agendada do agente: encerra a rodada em andamento (a tarefa continua instalada)
$null = schtasks /Query /TN $Tarefa 2>&1
if ($LASTEXITCODE -eq 0) {
    $null = schtasks /End /TN $Tarefa 2>&1
    Ok "Tarefa '$Tarefa': rodada em andamento encerrada (a tarefa continua instalada)."
} else {
    Info "Tarefa '$Tarefa' nao esta instalada (ok)."
}

# 2) Processos: ControleSeries.exe, ou python rodando padronizar_nomes_gui / controle_agente
$procs = @(Get-CimInstance Win32_Process | Where-Object {
    $_.ProcessId -ne $PID -and (
        $_.Name -ieq 'ControleSeries.exe' -or
        ($_.Name -match '^pythonw?\.exe$' -and $_.CommandLine -match 'padronizar_nomes_gui|controle_agente'))
} | Where-Object { $_.CommandLine -notmatch '--bot' })   # o bot dedicado (bot.ps1) nao e parado nem reaberto como janela
$gui = $procs | Where-Object { $_.CommandLine -and $_.CommandLine -notmatch '--agente' } | Select-Object -First 1
$agentes = @($procs | Where-Object { $_.CommandLine -match '--agente' })

if ($procs.Count -eq 0) {
    Info 'Nenhum processo do Controle de series estava aberto.'
} else {
    if ($gui)           { Info "Janela encontrada (PID $($gui.ProcessId))." }
    if ($agentes.Count) { Info "Agente em execucao: $($agentes.Count) processo(s)." }
    foreach ($p in $procs) {
        try { Stop-Process -Id $p.ProcessId -Force -ErrorAction Stop; Ok "Encerrado: $($p.Name) (PID $($p.ProcessId))." }
        catch { if (Get-Process -Id $p.ProcessId -ErrorAction SilentlyContinue) { Err "Nao consegui encerrar $($p.Name) (PID $($p.ProcessId)): $($_.Exception.Message)" } }
    }
    # espera sair de verdade
    $fim = (Get-Date).AddSeconds(10)
    while ((Get-Date) -lt $fim -and (@($procs | Where-Object { Get-Process -Id $_.ProcessId -ErrorAction SilentlyContinue }).Count -gt 0)) { Start-Sleep -Milliseconds 300 }
    $restou = @($procs | Where-Object { Get-Process -Id $_.ProcessId -ErrorAction SilentlyContinue })
    if ($restou.Count -gt 0) { Err 'Algum processo nao saiu. Feche pelo Gerenciador de Tarefas e rode de novo.'; return }
}

# 3) Marca de "janela aberta" velha (senao o agente acha que a janela ainda esta aberta por alguns minutos)
$ca = [char]0xE7; $o = [char]0xF5
foreach ($pasta in @((Join-Path $Base '_Organizador'), "C:\S$([char]0xE9)ries\_Organizador")) {
    $f = Join-Path $pasta 'gui_ativa.txt'
    if (Test-Path $f) { Remove-Item $f -Force -ErrorAction SilentlyContinue; Info "Removido: $f" }
}

# 4) Abrir a janela de novo (mesmo comando de antes; se nao estava aberta, procura o .exe ou o .py)
function Abrir($comando, $pasta) {
    $r = Invoke-CimMethod -ClassName Win32_Process -MethodName Create -Arguments @{ CommandLine = $comando; CurrentDirectory = $pasta }
    if ($r.ReturnValue -eq 0) { Ok "Janela aberta: $comando" } else { Err "Nao consegui abrir (codigo $($r.ReturnValue)): $comando" }
}
if ($SemAbrir) {
    Info 'Parametro -SemAbrir: nao reabri a janela.'
} elseif ($gui) {
    $dir = if ($gui.ExecutablePath -match 'python') { $Base } else { Split-Path -Parent $gui.ExecutablePath }
    Abrir $gui.CommandLine $dir
} else {
    $exe = @("C:\Automa$ca$($o)es\ControleSeries.exe", (Join-Path $Base 'dist\ControleSeries.exe')) | Where-Object { Test-Path $_ } | Select-Object -First 1
    $py  = Join-Path $Base 'padronizar_nomes_gui.py'
    $pyw = Get-Command pythonw.exe -ErrorAction SilentlyContinue
    if ($exe)                          { Abrir "`"$exe`"" (Split-Path -Parent $exe) }
    elseif ($pyw -and (Test-Path $py)) { Abrir "`"$($pyw.Source)`" `"$py`"" $Base }
    else                               { Warn 'Nao achei o ControleSeries.exe nem o pythonw/padronizar_nomes_gui.py. Abra o programa manualmente.' }
}

# 5) Agente
if ($RodarAgente) {
    $null = schtasks /Run /TN $Tarefa 2>&1
    if ($LASTEXITCODE -eq 0) { Ok "Tarefa '$Tarefa' disparada." } else { Warn "Nao consegui disparar a tarefa '$Tarefa'." }
} else {
    Info 'O agente volta sozinho na proxima rodada da tarefa agendada (a cada 15 min). Use -RodarAgente para rodar agora.'
}
Write-Host ''
