$ErrorActionPreference = "Stop"

$patterns = @(
    "TELEGRAM_TOKEN\s*=\s*\d{8,10}:[A-Za-z0-9_-]{30,}",
    "MNEMONIC\s*=\s*([a-z]+[\s]+){11,23}[a-z]+",
    "WALLET_ADDRESS\s*=\s*0x[a-fA-F0-9]{64}",
    "BALANCE_MANAGER_ID\s*=\s*0x[a-fA-F0-9]{64}"
)

$paths = Get-ChildItem -File -Recurse -Force |
    Where-Object {
        $_.FullName -notmatch "\\\.git\\" -and
        $_.FullName -notmatch "\\__pycache__\\" -and
        $_.Name -notin @(".env", ".env.example", "grid_state.json", "check-secrets.ps1") -and
        $_.Name -notlike ".env.*"
    }

$hits = @()
foreach ($path in $paths) {
    foreach ($pattern in $patterns) {
        if (Select-String -LiteralPath $path.FullName -Pattern $pattern -Quiet) {
            $hits += $path.FullName
            break
        }
    }
}

if ($hits.Count -gt 0) {
    Write-Host "Potential secrets found:" -ForegroundColor Red
    $hits | Sort-Object -Unique | ForEach-Object { Write-Host "  $_" }
    exit 1
}

Write-Host "No obvious secrets found." -ForegroundColor Green
