# Controle do BOT do Telegram do Controle de series, numa unica ferramenta. Rode na pasta do projeto:
#     .\bot.ps1                      -> menu
#     .\bot.ps1 iniciar              -> sobe o bot OCULTO (pythonw --bot): responde na hora, sem janela e sem depender do agente
#     .\bot.ps1 parar                -> para o bot
#     .\bot.ps1 reiniciar            -> parar + iniciar (use depois de atualizar os .py)
#     .\bot.ps1 status               -> mostra se esta rodando, o ultimo sinal de vida e as ultimas linhas do log
#     .\bot.ps1 log                  -> acompanha o log ao vivo (Ctrl+C para sair)
#     .\bot.ps1 logagente            -> acompanha ao vivo o log do AGENTE (pasta, legendas, avisos...; Ctrl+C para sair)
#     .\bot.ps1 env                  -> para o bot, abre o .env e pergunta se sobe de novo
#     .\bot.ps1 frente               -> roda o bot NESTA janela (Ctrl+C para parar) - bom para ver erros
#     .\bot.ps1 autoinicio               -> cria um atalho na pasta Inicializar do Windows: o bot sobe oculto quando VOCE fizer login (sem tarefa agendada)
#     .\bot.ps1 semautoinicio            -> remove esse atalho
#     -Boot (com autoinicio/semautoinicio): atalho na Inicializar de TODOS os usuarios (exige Administrador)
# Opcoes: -Python "C:\Caminho\python.exe"   -Exe (usa o ControleSeries.exe em vez do .py; precisa estar gerado com a versao nova)
# O bot dedicado le o Telegram com espera longa (resposta em ~1 s). Enquanto ele roda, a janela e o agente NAO leem o bot (so um programa por vez);
# a janela continua atualizando as abas quando o bot marca algo. Log: _Organizador\bot.log
param([ValidateSet("", "status", "parar", "iniciar", "reiniciar", "log", "env", "frente", "autoinicio", "semautoinicio", "atalho", "sematalho", "logagente")][string]$Acao = "",
      [string]$Python = "",
      [switch]$Boot,
      [switch]$Exe)
$pasta = $PSScriptRoot
if (-not $pasta) { $pasta = (Get-Location).Path; Write-Host "[AVISO] Rode como arquivo (.\bot.ps1), nao colando o texto no console. Usando a pasta atual: $pasta" -ForegroundColor Yellow }
$eAgudo = [char]0xE9      # e com acento (pasta C:\Series)
$pastasCfg = @((Join-Path $pasta "_Organizador"), "C:\S$($eAgudo)ries\_Organizador")
function Ok($m)    { Write-Host "[OK]    $m" -ForegroundColor Cyan }
function Aviso($m) { Write-Host "[AVISO] $m" -ForegroundColor Yellow }
function PastaCfg  { $x = $pastasCfg | Where-Object { Test-Path (Join-Path $_ "bot.log") } | Select-Object -First 1; if ($x) { return $x }; $x = $pastasCfg | Where-Object { Test-Path $_ } | Select-Object -First 1; if ($x) { return $x }; return $pastasCfg[0] }
function ArqLog    { Join-Path (PastaCfg) "bot.log" }
# agente.log: o mais recente entre as pastas conhecidas (projeto e C:\Series)
function ArqLogAgente {
    $c = @($pastasCfg | ForEach-Object { Join-Path $_ "agente.log" } | Where-Object { Test-Path $_ } | Sort-Object { (Get-Item $_).LastWriteTime } -Descending)
    if ($c.Count -gt 0) { return $c[0] }
    return (Join-Path $pastasCfg[0] "agente.log")
}
function ProcessosBot {
    Get-CimInstance Win32_Process -ErrorAction SilentlyContinue | Where-Object {
        $_.ProcessId -ne $PID -and $_.CommandLine -match '--bot' -and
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
function AcharPython($janela) { return ProcurarPython $(if ($janela) { "python.exe" } else { "pythonw.exe" }) }
function AcharExe {
    $ca = [char]0xE7; $o = [char]0xF5
    return @("C:\Automa$ca$($o)es\ControleSeries.exe", (Join-Path $pasta "dist\ControleSeries.exe")) | Where-Object { Test-Path $_ } | Select-Object -First 1
}
# Devolve @(programa, argumentos) conforme -Exe / pythonw
function ComandoBot($janela) {
    if ($Exe) {
        $e = AcharExe
        if (-not $e) { Aviso "ControleSeries.exe nao encontrado. Gere com:  .\gerar_exes.ps1 -Somente PadronizarSeries  (ou rode sem -Exe)."; return $null }
        return @($e, "--bot")
    }
    $py = AcharPython $janela
    if (-not $py) { Aviso "python nao encontrado. Rode  where.exe python  (ou  py -c `"import sys;print(sys.executable)`")  e use:  .\bot.ps1 iniciar -Python `"C:\Caminho\python.exe`""; return $null }
    if (-not (Test-Path (Join-Path $pasta "padronizar_nomes_gui.py"))) { Aviso "padronizar_nomes_gui.py nao esta em $pasta."; return $null }
    return @($py, "padronizar_nomes_gui.py --bot")
}
function IdadeSinal {
    $f = Join-Path (PastaCfg) "bot_ativo.txt"
    if (-not (Test-Path $f)) { return $null }
    try {
        $t = [double]::Parse(((Get-Content $f -Raw).Trim() -split ' ')[0], [Globalization.CultureInfo]::InvariantCulture)
        $agora = [DateTimeOffset]::UtcNow.ToUnixTimeSeconds()
        return [int]($agora - $t)
    } catch { return $null }
}

function Parar {
    $procs = @(ProcessosBot)
    foreach ($p in $procs) { Stop-Process -Id $p.ProcessId -Force -ErrorAction SilentlyContinue }
    for ($i = 0; $i -lt 10 -and @(ProcessosBot).Count -gt 0; $i++) { Start-Sleep -Seconds 1 }
    if (@(ProcessosBot).Count -gt 0) { Aviso "O bot ainda esta rodando. Se foi iniciado por outra conta, rode como Administrador."; return $false }
    foreach ($d in $pastasCfg) { $f = Join-Path $d "bot_ativo.txt"; if (Test-Path $f) { Remove-Item $f -Force -ErrorAction SilentlyContinue } }   # sinal velho
    if ($procs.Count -gt 0) { Ok "Bot parado ($($procs.Count) processo(s)). A janela/agente voltam a ler o bot." } else { Ok "O bot nao estava rodando." }
    return $true
}

function Iniciar {
    $rod = @(ProcessosBot)
    if ($rod.Count -gt 0) { Ok "O bot ja esta rodando (PID $($rod[0].ProcessId)). Para reiniciar escolha 'reiniciar'."; return }
    $cmd = ComandoBot $false
    if (-not $cmd) { return }
    if ($cmd[1] -match 'padronizar') { Start-Process -FilePath $cmd[0] -ArgumentList $cmd[1] -WorkingDirectory $pasta -WindowStyle Hidden }
    else { Start-Process -FilePath $cmd[0] -ArgumentList $cmd[1] -WorkingDirectory (Split-Path $cmd[0] -Parent) -WindowStyle Hidden }
    Ok "Bot iniciado em segundo plano ($($cmd[0]))."
    $rodando = $false
    for ($i = 0; $i -lt 10; $i++) { Start-Sleep -Seconds 1; if (@(ProcessosBot).Count -gt 0) { $rodando = $true; break } }
    if (-not $rodando) { Aviso "O bot nao ficou rodando. Use  .\bot.ps1 frente  para ver o erro."; return }
    $vivo = $false
    for ($i = 0; $i -lt 15; $i++) { $s = IdadeSinal; if ($null -ne $s -and $s -lt 30) { $vivo = $true; break }; Start-Sleep -Seconds 1 }
    if ($vivo) { Ok "Bot em execucao e respondendo (sinal de vida recente)." } else { Aviso "Processo ativo, mas sem sinal de vida ainda. Veja o log:  .\bot.ps1 log" }
    $log = ArqLog
    if (Test-Path $log) { Write-Host "--- log (ultimas linhas)"; Get-Content $log -Tail 6 -Encoding UTF8 }
}

function Frente {
    $rod = @(ProcessosBot)
    if ($rod.Count -gt 0) { Aviso "O bot ja esta rodando em segundo plano (PID $($rod[0].ProcessId)). Pare antes:  .\bot.ps1 parar"; return }
    $cmd = ComandoBot $true
    if (-not $cmd) { return }
    Ok "Rodando o bot NESTA janela. Ctrl+C para parar. (Erros aparecem no log:  _Organizador\bot.log)"
    Push-Location $pasta
    try { if ($cmd[1] -match 'padronizar') { & $cmd[0] "padronizar_nomes_gui.py" "--bot" } else { & $cmd[0] "--bot" } } finally { Pop-Location }
    Aviso "O bot terminou."
}

function Status {
    $p = @(ProcessosBot)
    if ($p.Count -gt 0) { Ok "Bot RODANDO (PID $($p[0].ProcessId))." } else { Aviso "Bot PARADO (a janela ou o agente atendem o Telegram, mais devagar)." }
    $s = IdadeSinal
    if ($null -ne $s) { if ($s -lt 60) { Ok "Ultimo sinal de vida ha $s s." } else { Aviso "Ultimo sinal de vida ha $s s (parado ou travado)." } }
    if (Test-Path (CaminhoAtalho)) { Ok "Inicia sozinho no login (atalho na pasta Inicializar)." } else { Write-Host "Inicio automatico: desligado (use .\bot.ps1 autoinicio)." }
    $log = ArqLog
    if (Test-Path $log) { Write-Host "--- $log (ultimas 12 linhas)"; Get-Content $log -Tail 12 -Encoding UTF8 } else { Write-Host "(ainda nao ha $log)" }
    $la = ArqLogAgente
    if (Test-Path $la) {
        $min = [int]((Get-Date) - (Get-Item $la).LastWriteTime).TotalMinutes
        Write-Host ""
        if ($min -le 20) { Ok "Agente: ultima atividade no log ha $min min." } else { Aviso "Agente: ultima atividade no log ha $min min (a tarefa agendada roda a cada 15 min; se passou disso, confira a tarefa)." }
        Write-Host "--- $la (ultimas 5 linhas; acompanhar ao vivo:  .\bot.ps1 logagente)"
        Get-Content $la -Tail 5 -Encoding UTF8
    } else { Write-Host "(ainda nao ha agente.log)" }
}

function CaminhoAtalho { Join-Path ([Environment]::GetFolderPath($(if ($Boot) { "CommonStartup" } else { "Startup" }))) "Bot Controle Series.lnk" }

function CriarAtalho {
    $cmd = ComandoBot $false
    if (-not $cmd) { return }
    $lnk = CaminhoAtalho
    try {
        $sh = New-Object -ComObject WScript.Shell
        $a = $sh.CreateShortcut($lnk)
        $a.TargetPath = $cmd[0]
        $a.Arguments = $cmd[1]
        $a.WorkingDirectory = $(if ($cmd[1] -match 'padronizar') { $pasta } else { Split-Path $cmd[0] -Parent })
        $a.WindowStyle = 7
        $a.Description = "Bot do Telegram - Controle de series"
        $a.Save()
        Ok "Atalho criado em: $lnk"
        Write-Host "O bot sobe oculto no proximo login. Para remover:  .\bot.ps1 semautoinicio"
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

function VerLogAgente {
    $log = ArqLogAgente
    if (-not (Test-Path $log)) { Aviso "Ainda nao ha agente.log (procurei em: $($pastasCfg -join ' | '))."; return }
    $min = [int]((Get-Date) - (Get-Item $log).LastWriteTime).TotalMinutes
    Write-Host "Acompanhando o log do agente: $log (ultima atividade ha $min min). Ctrl+C para sair..."
    Get-Content $log -Wait -Tail 30 -Encoding UTF8
}

function EditarEnv {
    $envp = Join-Path $pasta ".env"
    if (-not (Test-Path $envp)) { $acima = Join-Path (Split-Path $pasta -Parent) ".env"; if (Test-Path $acima) { $envp = $acima } }
    if (-not (Test-Path $envp)) {
        $ex = Join-Path $pasta ".env.example"
        if (Test-Path $ex) { Copy-Item $ex $envp; Ok "Criei o .env a partir do .env.example." } else { Aviso ".env nao encontrado."; return }
    }
    if (-not (Parar)) { return }
    Write-Host "Abrindo $envp  - salve e feche o Bloco de Notas para continuar."
    Start-Process notepad.exe -ArgumentList "`"$envp`"" -Wait
    $r = Read-Host "Subir o bot de novo? (S/N)"
    if ($r -match '^[sS]') { Iniciar } else { Write-Host "Bot continua parado. Para subir:  .\bot.ps1 iniciar" }
}

function Executar($a) {
    switch ($a) {
        "parar"     { [void](Parar) }
        "iniciar"   { Iniciar }
        "frente"    { Frente }
        "reiniciar" { if (Parar) { Start-Sleep -Seconds 2; Iniciar } }
        "status"    { Status }
        "log"       { VerLog }
        "env"       { EditarEnv }
        "logagente" { VerLogAgente }
        { $_ -in "autoinicio", "atalho" }       { CriarAtalho }
        { $_ -in "semautoinicio", "sematalho" } { RemoverAtalho }
    }
}

if ($Acao) { Executar $Acao; exit 0 }
while ($true) {
    Write-Host ""
    Write-Host "=== Bot do Telegram - Controle de series ==="
    Write-Host " 1) Status"
    Write-Host " 2) Parar"
    Write-Host " 3) Iniciar (oculto)"
    Write-Host " 4) Reiniciar"
    Write-Host " 5) Acompanhar o log"
    Write-Host " 6) Rodar nesta janela (primeiro plano, para ver erros)"
    Write-Host " 7) Iniciar com o Windows (criar atalho na pasta Inicializar)"
    Write-Host " 8) Remover o inicio com o Windows"
    Write-Host " 9) Acompanhar o log do AGENTE"
    Write-Host "10) Editar o .env (para, edita, pergunta se sobe)"
    Write-Host " 0) Sair"
    $o = Read-Host "Escolha"
    switch ($o) {
        "1" { Executar "status" }
        "2" { Executar "parar" }
        "3" { Executar "iniciar" }
        "4" { Executar "reiniciar" }
        "5" { Executar "log" }
        "6" { Executar "frente" }
        "7" { Executar "atalho" }
        "8" { Executar "sematalho" }
        "9" { Executar "logagente" }
        "10" { Executar "env" }
        "0" { exit 0 }
        default { Aviso "Opcao invalida." }
    }
}
