param([switch]$Versions)
$ErrorActionPreference = 'Stop'
$state = Join-Path $env:LOCALAPPDATA 'ClashEnvironment'
$pythonRoot = Join-Path $state 'Python'
$venvConfig = 'D:\VPN\network-agent\.venv\pyvenv.cfg'
$firstSetup = $false
$setupLock = [Threading.Mutex]::new($true, 'Local\ClashEnvironmentSetup', [ref]$firstSetup)

function Test-Python([string]$path) {
    if (!$path -or !(Test-Path -LiteralPath $path -PathType Leaf) -or
        !(Test-Path -LiteralPath (Join-Path (Split-Path $path) 'pythonw.exe') -PathType Leaf)) {
        return $false
    }
    $ErrorActionPreference = 'Continue'
    & $path -B -c 'import sys, tkinter; sys.exit(sys.version_info < (3, 11))' 2>$null
    return $LASTEXITCODE -eq 0
}

try {
    if (!$firstSetup) { throw 'Another setup window is already open.' }
    if ($env:PROCESSOR_ARCHITECTURE -ne 'AMD64' -and $env:PROCESSOR_ARCHITEW6432 -ne 'AMD64') {
        throw 'This package requires Windows x64.'
    }
    $identity = [Security.Principal.WindowsIdentity]::GetCurrent()
    if (([Security.Principal.WindowsPrincipal]::new($identity)).IsInRole(
        [Security.Principal.WindowsBuiltInRole]::Administrator)) {
        throw 'Open Install.cmd as your regular Windows user.'
    }

    $paths = @((Join-Path $pythonRoot 'python.exe'))
    if (Test-Path -LiteralPath $venvConfig) {
        $homeEntry = Get-Content -LiteralPath $venvConfig | Where-Object { $_ -like 'home = *' } | Select-Object -First 1
        if ($homeEntry) { $paths += Join-Path ($homeEntry.Substring(7).Trim()) 'python.exe' }
    }
    foreach ($key in @('HKCU:\Software\Python\PythonCore','HKLM:\Software\Python\PythonCore')) {
        $paths += @(Get-ChildItem -LiteralPath $key -ErrorAction SilentlyContinue | ForEach-Object {
            $location = Get-ItemProperty -LiteralPath ($_.PSPath + '\InstallPath') -ErrorAction SilentlyContinue
            if ($location.ExecutablePath) { $location.ExecutablePath }
        })
    }
    $python = $paths | Where-Object { Test-Python $_ } | Select-Object -First 1
    if (!$python) {
        $manifest = Get-Content -LiteralPath (Join-Path $PSScriptRoot 'dependencies.json') -Raw | ConvertFrom-Json
        $installer = Join-Path $PSScriptRoot ('vendor\' + $manifest.python.installFile)
        if ((Get-FileHash -LiteralPath $installer).Hash -ne $manifest.python.sha256) {
            throw 'Python setup failed the integrity check.'
        }
        Write-Host 'Installing a private Python runtime. This may take a minute.'
        $result = Start-Process -FilePath $installer -WindowStyle Hidden -Wait -PassThru -ArgumentList @(
            '/quiet', 'InstallAllUsers=0', ('TargetDir="{0}"' -f $pythonRoot), 'Include_launcher=0',
            'Include_test=0', 'Include_pip=0', 'Include_doc=0', 'Include_tcltk=1',
            'PrependPath=0', 'AssociateFiles=0', 'Shortcuts=0'
        )
        $python = Join-Path $pythonRoot 'python.exe'
        if ($result.ExitCode -ne 0 -or !(Test-Python $python)) {
            throw "Python installation failed (exit $($result.ExitCode))."
        }
    }
    $options = @()
    if ($Versions) { $options += '--versions' }
    & $python -B (Join-Path $PSScriptRoot 'windows_setup.py') @options
    exit $LASTEXITCODE
} catch {
    Write-Host $_.Exception.Message -ForegroundColor Red
    exit 1
} finally {
    if ($firstSetup) { $setupLock.ReleaseMutex() }
    $setupLock.Dispose()
}
