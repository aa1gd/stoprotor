# StopRotor container wrapper (Windows PowerShell). Linux/macOS equivalent: scripts/dev.sh
#
#   .\scripts\dev.ps1 build [-WithElements]   build the image (add SST-elements if requested)
#   .\scripts\dev.ps1 shell                   interactive shell in the container at /work
#   .\scripts\dev.ps1 test                    run the test suite inside the container
#   .\scripts\dev.ps1 run <cmd> [args...]     run any command in the container, e.g.
#                                               .\scripts\dev.ps1 run sst --version
#   .\scripts\dev.ps1 viz                     serve the visualizer at http://localhost:8080
#
# Engine: docker if installed, else podman. Override with $env:CONTAINER_ENGINE.
# If script execution is blocked, run once per terminal:
#   Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass
# NOTE: keep this file ASCII-only (Windows PowerShell 5.1 misreads UTF-8 without BOM).

# No param() block on purpose: arguments after the command (e.g. sst's "-n 4") must pass
# through untouched instead of being bound as PowerShell parameters.
$Command = if ($args.Count -ge 1) { [string]$args[0] } else { "help" }
$Rest    = if ($args.Count -ge 2) { [string[]]$args[1..($args.Count - 1)] } else { [string[]]@() }

$ErrorActionPreference = "Stop"

$Image = if ($env:STOPROTOR_IMAGE) { $env:STOPROTOR_IMAGE } else { "stoprotor-sim" }
$Repo  = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path

if ($env:CONTAINER_ENGINE) {
    $Engine = $env:CONTAINER_ENGINE
} elseif (Get-Command docker -ErrorAction SilentlyContinue) {
    $Engine = "docker"
} elseif (Get-Command podman -ErrorAction SilentlyContinue) {
    $Engine = "podman"
} else {
    Write-Error "Neither docker nor podman found on PATH. Install Docker Desktop."
    exit 1
}

# On Windows the container runs as its built-in non-root user 'dev'; Docker Desktop
# bind mounts do not need UID mapping or SELinux labels.
# Memory cap so a runaway simulation/compile can't exhaust the host's RAM.
$Mem = if ($env:STOPROTOR_MEM) { $env:STOPROTOR_MEM } else { "8g" }
$RunArgs = @("run", "--rm", "--memory=$Mem", "-v", "${Repo}:/work", "-w", "/work")
if (-not [Console]::IsInputRedirected -and -not [Console]::IsOutputRedirected) {
    $RunArgs += "-it"
}

function Invoke-Engine([string[]] $EngineArgs) {
    & $Engine @EngineArgs
    exit $LASTEXITCODE
}

switch ($Command) {
    "build" {
        $BuildArgs = @("build", "--memory=$Mem")
        if ($Rest -contains "-WithElements") { $BuildArgs += @("--build-arg", "BUILD_SST_ELEMENTS=1") }
        $BuildArgs += @("-t", $Image, "-f", (Join-Path $Repo "docker/Dockerfile"), (Join-Path $Repo "docker"))
        Invoke-Engine $BuildArgs
    }
    "shell" { Invoke-Engine ($RunArgs + @($Image, "bash")) }
    "test"  { Invoke-Engine ($RunArgs + @($Image, "bash", "tests/run_all.sh") + $Rest) }
    "run" {
        if ($Rest.Count -lt 1) { Write-Error "usage: .\scripts\dev.ps1 run <cmd> [args...]"; exit 2 }
        Invoke-Engine ($RunArgs + @($Image) + $Rest)
    }
    "viz" {
        $Port = if ($env:STOPROTOR_VIZ_PORT) { $env:STOPROTOR_VIZ_PORT } else { "8080" }
        Write-Host "Visualizer: http://localhost:$Port   (Ctrl-C to stop)"
        Invoke-Engine ($RunArgs + @("-p", "127.0.0.1:${Port}:8080", $Image, "python3", "-m", "http.server", "8080",
                                    "--bind", "0.0.0.0", "--directory", "/work/viz"))
    }
    { $_ -in "help", "-h", "--help" } {
        Get-Content $PSCommandPath | Select-Object -Skip 1 -First 11 | ForEach-Object { $_ -replace '^# ?', '' }
    }
    default {
        Write-Error "unknown command: $Command (try: build | shell | test | run | viz)"
        exit 2
    }
}
