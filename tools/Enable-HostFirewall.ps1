# Apply only after deciding to use the separately prepared hosting rule.
# Does not elevate itself, disable protection, change profiles, or configure a router.
param([switch]$Remove)
$ErrorActionPreference = 'Stop'
$projectRoot = [IO.Path]::GetFullPath((Split-Path $PSScriptRoot -Parent))
$engine = Join-Path $projectRoot 'play\host\engine.exe'
$ruleName = 'Codex-KotOR-Coop-Isolated-UDP27015'
$principal = [Security.Principal.WindowsPrincipal][Security.Principal.WindowsIdentity]::GetCurrent()
if (!$principal.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) {
    throw 'This specific firewall change requires an Administrator PowerShell. No changes were made.'
}
$existing = Get-NetFirewallRule -Name $ruleName -ErrorAction SilentlyContinue
if ($existing) {
    $app = $existing | Get-NetFirewallApplicationFilter
    if ($app.Program -ne $engine) { throw 'Rule name belongs to another executable; refusing to alter it.' }
}
if ($Remove) {
    if ($existing) { $existing | Remove-NetFirewallRule }
    'Removed only the named KotOR co-op rule, if it existed.'
    return
}
if (!(Test-Path -LiteralPath $engine)) { throw 'Prepared host executable is missing.' }
$review = Get-Content -LiteralPath (Join-Path $projectRoot 'local\package-review.json') -Raw | ConvertFrom-Json
$package = $review | Where-Object { $_.project -eq 'McChaffeeFAF/kotor-coop' }
$expected = ($package.members | Where-Object { $_.path -like '*/engine.exe' }).sha256
if ((Get-FileHash -LiteralPath $engine -Algorithm SHA256).Hash -ne $expected) { throw 'Host executable differs from the verified package.' }
if ($existing) {
    $port = $existing | Get-NetFirewallPortFilter
    if ($existing.Action -ne 'Allow' -or $existing.Direction -ne 'Inbound' -or
        $port.Protocol -ne 'UDP' -or $port.LocalPort -ne '27015') {
        throw 'An existing rule has different settings; no changes made.'
    }
    'The exact prepared rule already exists.'
    return
}
New-NetFirewallRule -Name $ruleName -DisplayName 'KotOR Co-op isolated Free Mode host' `
    -Description 'Isolated KotOR co-op host; UDP 27015 only.' `
    -Direction Inbound -Action Allow -Program $engine -Protocol UDP -LocalPort 27015 `
    -Profile Private,Public -Enabled True | Select-Object Name,Enabled,Direction,Action,Profile
