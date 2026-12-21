# Controle do AGENTE do Controle de series (roda sempre, sem janela). Rode na pasta do projeto:
#     .\agente.ps1                   -> menu
#     .\agente.ps1 iniciar           -> sobe o agente OCULTO em modo continuo (--agente --loop 15): confere a pasta de series a cada 60 s,
#                                       renomeia/move video e legenda, remove assistidos, baixa legendas e manda avisos
#     .\agente.ps1 parar             -> para o agente
#     .\agente.ps1 reiniciar         -> parar + iniciar (use depois de atualizar os .py)
#     .\agente.ps1 status            -> mostra se esta rodando e as ultimas linhas do log
#     .\agente.ps1 log               -> acompanha o log ao vivo (Ctrl+C para sair)
#     .\agente.ps1 atalho            -> cria um atalho na pasta Inicializar do Windows: o agente sobe oculto quando VOCE fizer login (sem tarefa agendada)
#     .\agente.ps1 sematalho         -> remove esse atalho
# Opcoes: -Python "C:\Caminho\python.exe"   -Exe (usa o ControleSeries.exe em vez do .py; precisa estar gerado com a versao nova)
#         -Minutos 15 (intervalo da rodada completa: calendario, streaming, legendas, avisos)
# Se a tarefa agendada antiga (ControleSeriesAgente) ainda existir, desative-a para nao rodar duas vezes:
#     Disable-ScheduledTask -TaskName ControleSeriesAgente      (PowerShell como administrador)
# Log: _Organizador\agente.log
param([ValidateSet("", "parar", "iniciar", "reiniciar", "status", "log", "atalho", "sematalho")][string]$Acao = "",
      [string]$Python = "",
      [int]$Minutos = 15,
      [switch]$Exe)
$pasta = $PSScriptRoot
if (-not $pasta) { $pasta = (Get-Location).Path; Write-Host "[AVISO] Rode como arquivo (.\agente.ps1), nao colando o texto no console. Usando a pasta atual: $pasta" -ForegroundColor Yellow }
$eAgudo = [char]0xE9      # e com acento (pasta C:\Series)
$pastasCfg = @((Join-Path $pasta "_Organizador"), "C:\S$($eAgudo)ries\_Organizador")
function Ok($m)    { Write-Host "[OK]    $m" -ForegroundColor Cyan }
function Aviso($m) { Write-Host "[AVISO] $m" -ForegroundColor Yellow }
function PastaCfg  { $x = $pastasCfg | Where-Object { Test-Path (Join-Path $_ "agente.log") } | Select-Object -First 1; if ($x) { return $x }; $x = $pastasCfg | Where-Object { Test-Path $_ } | Select-Object -First 1; if ($x) { return $x }; return $pastasCfg[0] }
function ArqLog    { Join-Path (PastaCfg) "agente.log" }
function ProcessosAgente {
    Get-CimInstance Win32_Process -ErrorAction SilentlyContinue | Where-Object {
        $_.ProcessId -ne $PID -and $_.CommandLine -match '--agente' -and
        ($_.Name -ieq 'ControleSeries.exe' -or ($_.Name -match '^pythonw?\.exe$' -and $_.CommandLine -match 'padronizar_nomes_gui'))
    }
}
function ProcurarPython($nome) {
    # 1) -Python informado; 2) PATH (ignora o atalho falso da Microsoft Store); 3) lancador "py"; 4) pastas padrao de instalacao
    if ($Python -and (Test-Path $Python)) { $c = Join-Path (Split-Path $Python -Parent) $nome; if (Test-Path $c) { return $c }; return $Python }
    $c = Get-Command $nome -ErrorAction SilentlyContinue
    if ($c -and $c.Source -notlike "*WindowsApps*") { return $c.Source }
    $py = Get-Command py.exe -ErrorAction SilentlyContinue
    if ($py) {
        $exe = & $py.Source -3 -c "import sys;print(sys.executable)" 2>$null
        if ($exe -and (Test-Path $exe)) { $c = Join-Path (Split-Path $exe -Parent) $nome; if (Test-Path $c) { return $c } }
    }
    $bases = @("$env:LOCALAPPDATA\Programs\Python", $env:ProgramFiles, ${env:ProgramFiles(x86)}, "C:\")
    foreach ($b in $bases) {
        if (-not $b -or -not (Test-Path $b)) { continue }
        foreach ($d in @(Get-ChildItem $b -Directory -Filter "Python3*" -ErrorAction SilentlyContinue | Sort-Object Name -Descending)) {
            $c = Join-Path $d.FullName $nome
            if (Test-Path $c) { return $c }
        }
    }
    return $null
}
function AcharExe {
    $ca = [char]0xE7; $o = [char]0xF5
    return @("C:\Automa$ca$($o)es\ControleSeries.exe", (Join-Path $pasta "dist\ControleSeries.exe")) | Where-Object { Test-Path $_ } | Select-Object -First 1
}
# Devolve @(programa, argumentos)
function ComandoAgente {
    if ($Exe) {
        $e = AcharExe
        if (-not $e) { Aviso "ControleSeries.exe nao encontrado. Gere com:  .\gerar_exes.ps1 -Somente PadronizarSeries  (ou rode sem -Exe)."; return $null }
        return @($e, "--agente --loop $Minutos")
    }
    $py = ProcurarPython "pythonw.exe"
    if (-not $py) { Aviso "pythonw nao encontrado. Rode  where.exe python  e use:  .\agente.ps1 iniciar -Python `"C:\Caminho\python.exe`""; return $null }
    if (-not (Test-Path (Join-Path $pasta "padronizar_nomes_gui.py"))) { Aviso "padronizar_nomes_gui.py nao esta em $pasta."; return $null }
    return @($py, "padronizar_nomes_gui.py --agente --loop $Minutos")
}
function Iniciar {
    $rod = @(ProcessosAgente)
    if ($rod.Count -gt 0) { Aviso "O agente ja esta rodando (PID $($rod[0].ProcessId)). Use  .\agente.ps1 reiniciar  para carregar arquivos novos."; return }
    $cmd = ComandoAgente
    if (-not $cmd) { return }
    if ($cmd[1] -match 'padronizar') { Start-Process -FilePath $cmd[0] -ArgumentList $cmd[1] -WorkingDirectory $pasta -WindowStyle Hidden }
    else { Start-Process -FilePath $cmd[0] -ArgumentList $cmd[1] -WorkingDirectory (Split-Path $cmd[0] -Parent) -WindowStyle Hidden }
    Ok "Agente iniciado em segundo plano ($($cmd[0]))."
    $rodando = $false
    for ($i = 0; $i -lt 10; $i++) { Start-Sleep -Seconds 1; if (@(ProcessosAgente).Count -gt 0) { $rodando = $true; break } }
    if ($rodando) { Ok "Agente em execucao. Confere a pasta a cada 60 s; rodada completa a cada $Minutos min." } else { Aviso "O agente nao ficou rodando. Teste em primeiro plano:  python padronizar_nomes_gui.py --agente" }
    $log = ArqLog
    if (Test-Path $log) { Write-Host "--- log (ultimas linhas)"; Get-Content $log -Tail 6 -Encoding UTF8 }
}
function Parar {
    $p = @(ProcessosAgente)
    foreach ($x in $p) { Stop-Process -Id $x.ProcessId -Force -ErrorAction SilentlyContinue }
    if ($p.Count -gt 0) { Ok "Agente parado ($($p.Count) processo(s))." } else { Ok "O agente nao estava rodando." }
    return $true
}
function CaminhoAtalho { Join-Path ([Environment]::GetFolderPath("Startup")) "Agente Controle Series.lnk" }
function Status {
    $p = @(ProcessosAgente)
    if ($p.Count -gt 0) { Ok "Agente RODANDO (PID $($p[0].ProcessId))." } else { Aviso "Agente PARADO. Inicie:  .\agente.ps1 iniciar" }
    if (Test-Path (CaminhoAtalho)) { Ok "Inicia sozinho no login (atalho na pasta Inicializar)." } else { Write-Host "Inicio automatico: desligado (use .\agente.ps1 atalho)." }
    $log = ArqLog
    if (Test-Path $log) { Write-Host "--- $log (ultimas 12 linhas)"; Get-Content $log -Tail 12 -Encoding UTF8 } else { Write-Host "(ainda nao ha $log)" }
}
function CriarAtalho {
    $cmd = ComandoAgente
    if (-not $cmd) { return }
    $lnk = CaminhoAtalho
    try {
        $sh = New-Object -ComObject WScript.Shell
        $a = $sh.CreateShortcut($lnk)
        $a.TargetPath = $cmd[0]
        $a.Arguments = $cmd[1]
        $a.WorkingDirectory = $(if ($cmd[1] -match 'padronizar') { $pasta } else { Split-Path $cmd[0] -Parent })
        $a.WindowStyle = 7
        $a.Description = "Agente do Controle de series (modo continuo)"
        $a.Save()
        Ok "Atalho criado em: $lnk"
        Write-Host "O agente sobe oculto no proximo login. Para remover:  .\agente.ps1 sematalho"
        Aviso "Se o antivirus (Bitdefender) bloquear o atalho, peca ao administrador para liberar $pasta."
    } catch { Aviso "Nao consegui criar o atalho: $($_.Exception.Message)" }
}
function RemoverAtalho {
    $lnk = CaminhoAtalho
    if (Test-Path $lnk) { Remove-Item $lnk -Force -ErrorAction SilentlyContinue; Ok "Atalho removido." } else { Ok "Nao havia atalho de inicializacao." }
}
function VerLog {
    $log = ArqLog
    if (-not (Test-Path $log)) { Aviso "Ainda nao ha $log."; return }
    Write-Host "Acompanhando o log (Ctrl+C para sair)..."
    Get-Content $log -Wait -Tail 30 -Encoding UTF8
}
function Executar($a) {
    switch ($a) {
        "parar"     { [void](Parar) }
        "iniciar"   { Iniciar }
        "reiniciar" { if (Parar) { Start-Sleep -Seconds 2; Iniciar } }
        "status"    { Status }
        "log"       { VerLog }
        "atalho"    { CriarAtalho }
        "sematalho" { RemoverAtalho }
    }
}
if ($Acao) { Executar $Acao; exit 0 }
while ($true) {
    Write-Host ""
    Write-Host "=== Agente - Controle de series ==="
    Write-Host " 1) Status"
    Write-Host " 2) Parar"
    Write-Host " 3) Iniciar (oculto, continuo)"
    Write-Host " 4) Reiniciar"
    Write-Host " 5) Acompanhar o log"
    Write-Host " 6) Iniciar com o Windows (criar atalho na pasta Inicializar)"
    Write-Host " 7) Remover o inicio com o Windows"
    Write-Host " 0) Sair"
    $o = Read-Host "Escolha"
    switch ($o) {
        "1" { Executar "status" }
        "2" { Executar "parar" }
        "3" { Executar "iniciar" }
        "4" { Executar "reiniciar" }
        "5" { Executar "log" }
        "6" { Executar "atalho" }
        "7" { Executar "sematalho" }
        "0" { exit 0 }
        default { Aviso "Opcao invalida." }
    }
}
