#Requires -Version 7
[CmdletBinding()]
param(
    [Parameter(Mandatory)][string]$Standalone,
    [string]$ClientRoot,
    [string]$Navigation,
    [ValidateSet(1,2,3,4)][int[]]$Seats = @(1,2,3,4),
    [ValidateRange(1024,65535)][int]$Port = 38431,
    [ValidateSet('cantina','starport','infirmary')][string]$Level = 'cantina',
    [string]$StateDirectory,
    [string]$CampaignArt
)
$ErrorActionPreference = 'Stop'
$standalonePath = (Resolve-Path -LiteralPath $Standalone).Path
$suffix = if ($Level -eq 'cantina') { '' } else { "-$Level" }
if (!$StateDirectory) { $StateDirectory = Join-Path $PSScriptRoot ".local/arena$suffix" }
if ($Level -eq 'starport' -and !$PSBoundParameters.ContainsKey('Port')) { $Port = 38432 }
if ($Level -eq 'infirmary' -and !$PSBoundParameters.ContainsKey('Port')) { $Port = 38433 }
$state = [IO.Path]::GetFullPath($StateDirectory)
if ($ClientRoot) { $ClientRoot = (Resolve-Path -LiteralPath $ClientRoot).Path }
$endpoint = "http://127.0.0.1:$Port"
$hostProcess = $null
Push-Location $PSScriptRoot
try {
    if (!$Navigation) { $Navigation = Join-Path $PSScriptRoot ".local/navigation$suffix.json" }
    $Navigation = $ExecutionContext.SessionState.Path.GetUnresolvedProviderPathFromPSPath($Navigation)
    $recipe = Join-Path $PSScriptRoot "navigation-$Level.json"
    $recipeArgs = @()
    if (Test-Path -LiteralPath $recipe) { $recipeArgs = @($recipe) }
    $cached = if (Test-Path -LiteralPath $Navigation) { Get-Content -Raw -LiteralPath $Navigation | ConvertFrom-Json }
    $recipeChanged = $ClientRoot -and $recipeArgs.Count -and $cached.recipe_sha256 -ne (Get-FileHash -LiteralPath $recipe).Hash
    if ($recipeChanged -or !$cached.entrances -or ($ClientRoot -and ($null -eq $cached.walls -or ($recipeArgs.Count -and !$cached.platforms)))) {
        if (!$ClientRoot) { throw 'Supply -Navigation from the local SWG installation, or -ClientRoot to generate it.' }
        $retail = (Get-Content -Raw (Join-Path $ClientRoot '.local/content-packs/pre-cu.json') | ConvertFrom-Json).source_root
        $null = New-Item -ItemType Directory -Force (Split-Path -Parent $Navigation)
        $manifest = Join-Path $state "action-pack.json"
        & python levels.py $Level $manifest
        if ($LASTEXITCODE) { throw "Failed to prepare $Level manifest" }
        $pending = "$Navigation.$([guid]::NewGuid()).tmp"
        try {
            & cargo run --locked --manifest-path (Join-Path $ClientRoot 'Cargo.toml') -p poc-client --bin action-navigation -- $manifest $retail $pending @recipeArgs
            if ($LASTEXITCODE) { throw 'Local arena navigation extraction failed' }
            [IO.File]::Move($pending, $Navigation, $true)
        } finally {
            [IO.File]::Delete($pending)
        }
    }
    & cmake -S engine -B build
    if ($LASTEXITCODE) { throw 'CMake configuration failed' }
    & cmake --build build --config Release
    if ($LASTEXITCODE) { throw 'JK2 kernel build failed' }
    & cargo build --locked --release --manifest-path realm/Cargo.toml --target wasm32-unknown-unknown --target-dir target
    if ($LASTEXITCODE) { throw 'Realm build failed' }
    $kernel = Get-ChildItem -LiteralPath build -File -Recurse | Where-Object { $_.Name -in @('jk2_arena.dll','libjk2_arena.so','libjk2_arena.dylib') } | Select-Object -First 1
    if (!$kernel) { throw 'Built combat library missing' }
    $wasm = (Resolve-Path 'target/wasm32-unknown-unknown/release/survivor_realm.wasm').Path
    $probe = [Net.Sockets.TcpClient]::new()
    try { try { $probe.Connect('127.0.0.1',$Port) } catch [Net.Sockets.SocketException] {}
          if ($probe.Connected) { throw "Port $Port is already occupied" } }
    finally { $probe.Dispose() }
    $hostProcess = & ./Start-Realm.ps1 -Standalone $standalonePath -StateDirectory (Join-Path $state 'host') -Port $Port -Background
    $ready = $false
    for ($i=0; $i -lt 80; $i++) {
        if ($hostProcess.HasExited) { throw 'The arena host exited during startup' }
        try { $null = Invoke-WebRequest "$endpoint/v1/ping" -TimeoutSec 2 -NoProxy; $ready = $true; break } catch { Start-Sleep -Milliseconds 250 }
    }
    if (!$ready) { throw 'The arena host did not become ready' }
    $profiles = Join-Path $state 'profiles'
    if (!(Test-Path -LiteralPath $profiles)) {
        & python server.py provision $wasm --endpoint $endpoint --profiles $profiles --level $Level
        if ($LASTEXITCODE) { throw 'Provisioning failed' }
    }
    $levelFile = Join-Path $profiles 'level'
    $savedLevel = if (Test-Path -LiteralPath $levelFile) { (Get-Content -Raw -LiteralPath $levelFile).Trim() } else { 'cantina' }
    if ($savedLevel -ne $Level) { throw "This realm was provisioned for $savedLevel. Choose its original level or a fresh state directory." }
    $published = (Get-Content -Raw -LiteralPath (Join-Path $profiles 'module.sha256')).Trim()
    if ($published -ine (Get-FileHash -Algorithm SHA256 $wasm).Hash) {
        throw 'The persisted realm uses another module build. Use its original checkout or provision a fresh state directory.'
    }
    $worker = Join-Path $profiles 'worker.json'
    if ((Get-Content -Raw -LiteralPath $worker | ConvertFrom-Json).endpoint -cne $endpoint) {
        throw "The existing realm profiles belong to another endpoint. Use the original port or a fresh state directory."
    }
    if ($ClientRoot) {
        $artArgs = if ($CampaignArt -and $Level -eq 'cantina') { @('--campaign-art', $CampaignArt) } else { @() }
        foreach ($seat in $Seats) {
            & python install.py $ClientRoot (Join-Path $profiles "player-$seat.json") @artArgs
            if ($LASTEXITCODE) { throw 'Client installation failed' }
        }
    }
    Write-Host 'Survivor Arena is ready. Start the compatible Bevy client and choose Custom, then Survivor Arena.'
    $careerArgs = @()
    if ($Level -eq 'cantina') {
        foreach ($venue in 'infirmary','starport') {
            $data = Join-Path (Split-Path -Parent $Navigation) "navigation-$venue.json"
            if (!$ClientRoot) {
                if (Test-Path -LiteralPath $data) { $careerArgs += @('--campaign-navigation',$venue,$data) }
                continue
            }
            $manifest = Join-Path $state "career-$venue.json"
            & python levels.py $venue $manifest
            if ($LASTEXITCODE) { throw "Failed to prepare $venue" }
            if (!(Test-Path -LiteralPath $data)) {
                $retail = (Get-Content -Raw (Join-Path $ClientRoot '.local/content-packs/pre-cu.json') | ConvertFrom-Json).source_root
                $pending = "$data.$([guid]::NewGuid()).tmp"
                try {
                    & cargo run --locked --manifest-path (Join-Path $ClientRoot 'Cargo.toml') -p poc-client --bin action-navigation -- $manifest $retail $pending
                    if ($LASTEXITCODE) { throw "Failed to extract $venue navigation" }
                    [IO.File]::Move($pending, $data, $true)
                } finally {
                    [IO.File]::Delete($pending)
                }
            }
            $careerArgs += @('--campaign-navigation',$venue,$data)
        }
    }
    & python server.py serve --profile $worker --kernel $kernel.FullName --navigation $Navigation @careerArgs
    if ($LASTEXITCODE) { throw 'Arena worker stopped' }
} finally {
    if ($hostProcess -and !$hostProcess.HasExited) { $hostProcess.Kill(); $hostProcess.WaitForExit() }
    Pop-Location
}
