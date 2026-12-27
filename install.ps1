# Installs Agent Talkback on Windows, or updates it. Run it in PowerShell:
#
#   irm https://raw.githubusercontent.com/alts-agency/agent-talkback/main/install.ps1 | iex
#
# TALKBACK_DIR picks the folder. For tests: TALKBACK_ZIP (a local zip, no download) and TALKBACK_NO_START=1
# (no start, no spoken reply, no window).
# `iex` runs this in the user's own window: everything stays inside one script block and nothing calls exit.
# Plain ASCII only, for Windows PowerShell 5.1.

& {
    $ErrorActionPreference = 'Stop'
    $ProgressPreference = 'SilentlyContinue'    # the progress bar makes downloads crawl in Windows PowerShell

    $firstReply = 'Talkback is installed, and this is its free voice. Next, tell your AI agent to set up Talkback, and give it the Talkback folder shown in PowerShell.'
    $updateReply = 'Talkback is updated and running again.'

    function Say($line) { Write-Host $line }

    # The command that runs a Python 3.11+ with tkinter (the setup window needs it), or nothing.
    function Find-Python {
        $candidates = @(@('py', '-3'), @('python'))
        # where a per-user install lands: this window's PATH does not have it yet
        Get-ChildItem -Path "$env:LOCALAPPDATA\Programs\Python\Python3*\python.exe" -ErrorAction SilentlyContinue |
            Sort-Object { [int]($_.Directory.Name -replace '\D') } -Descending |
            ForEach-Object { $candidates += , @($_.FullName) }
        foreach ($candidate in $candidates) {
            if (-not (Get-Command $candidate[0] -ErrorAction SilentlyContinue)) { continue }
            if (Test-Python $candidate) { return , $candidate }
        }
    }

    # Runs it: the Microsoft Store's stand-in python.exe is on PATH of a PC with no Python, and fails here.
    function Test-Python($command) {
        $ErrorActionPreference = 'Continue'
        $exe, $rest = $command
        try {
            & $exe @($rest | Where-Object { $_ }) -c 'import sys, tkinter, venv; sys.exit(0 if sys.version_info >= (3, 11) else 1)' 2>$null | Out-Null
        } catch { return $false }
        return $LASTEXITCODE -eq 0
    }

    function Install-Python {
        $byHand = 'install Python 3.11 or newer from https://www.python.org/downloads/windows/ and run this line again.'
        if (-not (Get-Command winget -ErrorAction SilentlyContinue)) { throw "no Python and no winget here; $byHand" }
        Say 'No Python 3.11 or newer found. Installing Python 3.12 for your account with winget...'
        winget install -e --id Python.Python.3.12 --scope user --source winget --silent --accept-package-agreements --accept-source-agreements | Out-Host
        $found = Find-Python
        if (-not $found) { throw "winget did not give a working Python; $byHand" }
        return , $found
    }

    # Is this process Talkback (or its setup window) of this folder, and no other? By the script it runs: named with its
    # full path, or bare when the folder's own Python runs it. Anything else is left alone.
    function Test-FromFolder($exe, $line, $dir) {
        $line = "$line".Replace('/', '\')
        $upToScript = '^\s*("[^"]*"|\S+)\s+(-[A-Za-z]+\s+)*"?'     # the program, then its switches
        $script = '(talkback|console)\.py("|\s|$)'
        if ($line -match ($upToScript + [regex]::Escape("$dir\") + $script)) { return $true }
        return "$exe".StartsWith("$dir\.venv\", [StringComparison]::OrdinalIgnoreCase) -and
               $line -match ($upToScript + '(\.\\)?' + $script)
    }

    function Find-Running($dir) {
        Get-CimInstance Win32_Process -Filter "Name LIKE 'python%'" -ErrorAction SilentlyContinue |
            Where-Object { Test-FromFolder $_.ExecutablePath $_.CommandLine $dir }
    }

    # A running copy holds files in the venv open and keeps the old code.
    function Stop-Running($dir) {
        $until = (Get-Date).AddSeconds(15)
        while ($running = @(Find-Running $dir)) {
            if ((Get-Date) -gt $until) { throw "could not stop the Talkback running from $dir. Quit it from its tray icon and run this line again." }
            $running | ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }
            Start-Sleep -Milliseconds 500
        }
    }

    # Something on Talkback's port that is not stopped by us: a copy from another folder.
    function Assert-NoOtherCopy($dir) {
        if ($env:TALKBACK_NO_START -eq '1') { return }
        if (Test-Answering (Get-Port $dir)) {
            throw 'Talkback is running. Right-click its tray icon, choose Quit, close its setup window, then run this line again.'
        }
    }

    function Get-Port($dir) {
        try { $port = (Get-Content -Raw -LiteralPath "$dir\settings.json" | ConvertFrom-Json).port } catch { $port = $null }
        if ($port) { return $port }
        return 47800
    }

    function Test-Answering($port) {
        try { Invoke-RestMethod -Uri "http://127.0.0.1:$port/status" -TimeoutSec 2 | Out-Null; return $true } catch { return $false }
    }

    function Get-Release($work) {
        if ($env:TALKBACK_ZIP) {
            $zip = $ExecutionContext.SessionState.Path.GetUnresolvedProviderPathFromPSPath($env:TALKBACK_ZIP)
            Say "Using $zip"
        } else {
            Say 'Downloading the latest release from GitHub...'
            [Net.ServicePointManager]::SecurityProtocol = [Net.ServicePointManager]::SecurityProtocol -bor [Net.SecurityProtocolType]::Tls12
            $release = Invoke-RestMethod -Uri 'https://api.github.com/repos/alts-agency/agent-talkback/releases/latest' -UseBasicParsing
            $zip = Join-Path $work 'talkback.zip'
            Invoke-WebRequest -Uri $release.zipball_url -OutFile $zip -UseBasicParsing
        }
        $unpacked = Join-Path $work 'unpacked'
        Add-Type -AssemblyName System.IO.Compression.FileSystem
        [IO.Compression.ZipFile]::ExtractToDirectory($zip, $unpacked)
        # GitHub puts everything under one folder
        $root = @($unpacked) + @(Get-ChildItem -LiteralPath $unpacked -Directory | ForEach-Object { $_.FullName }) |
            Where-Object { Test-Path -LiteralPath (Join-Path $_ 'talkback.py') } | Select-Object -First 1
        if (-not $root) { throw "$zip is not a Talkback release: there is no talkback.py in it." }
        return $root
    }

    function Start-Talkback($dir, $reply, $newInstall) {
        Say 'Starting Talkback...'
        $pythonw = "$dir\.venv\Scripts\pythonw.exe"
        Start-Process -FilePath $pythonw -ArgumentList "`"$dir\talkback.py`"", '--quiet' -WorkingDirectory $dir
        $port = Get-Port $dir
        $until = (Get-Date).AddSeconds(60)      # a first start can be slow while Windows scans the new files
        while (-not (Test-Answering $port)) {
            if ((Get-Date) -gt $until) { throw "Talkback did not start; $dir\talkback.log may say why." }
            Start-Sleep -Milliseconds 500
        }
        # from the Talkback folder: send.py writes its .talkback.json into the folder it runs in
        Push-Location -LiteralPath $dir
        try { & "$dir\.venv\Scripts\python.exe" send.py --source talkback --text $reply } finally { Pop-Location }
        if ($newInstall) {
            Say 'Opening the setup window...'
            Start-Process -FilePath $pythonw -ArgumentList "`"$dir\console.py`"" -WorkingDirectory $dir
        }
    }

    $work = $null
    $stopped = $false
    try {
        $dir = $env:TALKBACK_DIR
        if (-not $dir) { $dir = Join-Path $env:LOCALAPPDATA 'Programs\AgentTalkback' }
        $dir = $ExecutionContext.SessionState.Path.GetUnresolvedProviderPathFromPSPath($dir).TrimEnd('\')
        $update = Test-Path -LiteralPath "$dir\talkback.py"
        if (-not $update -and (Test-Path -LiteralPath $dir) -and (Get-ChildItem -LiteralPath $dir -Force)) {
            throw "$dir has files in it and is not a Talkback folder. Empty it, or set TALKBACK_DIR to another folder."
        }
        # before anything is touched: when this folder's Talkback is not running, nothing may be on the port
        if (-not (Find-Running $dir | Where-Object { $_.CommandLine -match 'talkback\.py' })) { Assert-NoOtherCopy $dir }

        Say 'Looking for Python 3.11 or newer...'
        $python = Find-Python
        if (-not $python) { $python = Install-Python }

        $work = Join-Path ([IO.Path]::GetTempPath()) ('talkback-install-' + [guid]::NewGuid().ToString('N'))
        New-Item -ItemType Directory -Path $work | Out-Null
        $root = Get-Release $work

        # only now that the release is here
        if (Find-Running $dir) {
            Say 'Stopping the Talkback running from this folder...'
            Stop-Running $dir
            $stopped = $true
        }
        Assert-NoOtherCopy $dir

        # copied over what is there; the release has no settings.json, key files or .venv, so those stay
        Say "$(if ($update) { 'Updating' } else { 'Installing' }) Talkback in $dir..."
        New-Item -ItemType Directory -Force -Path $dir | Out-Null
        Get-ChildItem -LiteralPath $root -Force | Copy-Item -Destination $dir -Recurse -Force

        $venvPython = "$dir\.venv\Scripts\python.exe"
        if (-not ((Test-Path -LiteralPath $venvPython) -and (Test-Python @($venvPython)))) {
            Say 'Making its own Python environment...'
            $exe, $rest = $python
            & $exe @($rest | Where-Object { $_ }) -m venv "$dir\.venv"
            if ($LASTEXITCODE -ne 0) { throw "Python could not make $dir\.venv." }
        }
        Say 'Installing the packages it needs...'
        & $venvPython -m pip install --disable-pip-version-check --quiet -r "$dir\requirements.txt"
        if ($LASTEXITCODE -ne 0) { throw 'pip could not install the packages (its message is above). Check your connection and run this line again.' }

        if ($env:TALKBACK_NO_START -ne '1') {
            # a first start writes settings.json: without it nobody has heard the first reply, not even after a failed try
            $heard = Test-Path -LiteralPath "$dir\settings.json"
            # fetched now, or the first reply would be silent while it downloads; an update has it already and says nothing
            $fetch = 'import talkback
if any(not path.is_file() for path, _ in talkback._local_files()):
    print(''Downloading the voice (about 72 MB, once)...'', flush=True)
    talkback.fetch_local_voice()'
            Push-Location -LiteralPath $dir
            try { & $venvPython -c $fetch } finally { Pop-Location }
            if ($LASTEXITCODE -ne 0) { Say 'The voice did not download (the message is above). Talkback tries again at your first reply.' }
            Start-Talkback $dir $(if ($heard) { $updateReply } else { $firstReply }) (-not $heard)
        }
        Say 'Done. Next, tell your AI agent "Set up Talkback" and give it this folder:'
        Say $dir
    } catch {
        $after = if ($stopped) { ' Talkback was stopped for the update; run this line again to finish it.' }
        Say "Install stopped: $(($_.Exception.Message -replace '\s+', ' ').Trim())$after"
    } finally {
        if ($work) { Remove-Item -LiteralPath $work -Recurse -Force -ErrorAction SilentlyContinue }
    }
}
