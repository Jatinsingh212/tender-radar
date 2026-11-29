# Deploy Tender Radar, the same way as the Manufacturing Atlas:
#   1. backend + API on Vercel (team Adinos)  ->  https://tender-radar-tau.vercel.app
#   2. the page on Cloudflare Pages, API forwarded to Vercel  ->  https://tender-radar-3lq.pages.dev
# Run from your own desktop (double-click DEPLOY_TENDER_RADAR.cmd): a Vercel login, if needed, opens a browser.
$ErrorActionPreference = 'Continue'
$here = Split-Path -Parent $MyInvocation.MyCommand.Path
$log = Join-Path $here 'deploy_live.log'
try { Start-Transcript -Path $log -Append | Out-Null } catch {}

$env:PATH = "C:\Program Files\nodejs;C:\Users\HP\AppData\Roaming\npm;" + $env:PATH
$app = Join-Path $here 'tender_dashboard'
Set-Location $app

function Stop-Deploy($code) {
    try { Stop-Transcript | Out-Null } catch {}
    Read-Host "Press Enter to close"
    exit $code
}

Write-Host ""
Write-Host "  Tender Radar - production deploy (Vercel, then Cloudflare)" -ForegroundColor Cyan

# 1. Seed snapshot: public tender data only, used by Vercel if it has no saved database yet
Write-Host "  Preparing seed snapshot (make_seed.py)..." -ForegroundColor Gray
$py = Join-Path $here '.venv\Scripts\python.exe'
if (-not (Test-Path $py)) { $py = 'python' }
& $py make_seed.py

# 2. Vercel: use the existing sign-in if it can reach the Adinos team, else a saved token, else a browser login
$vercelArgs = @('--prod', '--yes', '--scope', 'adinos')
vercel project ls --scope adinos 2>&1 | Out-Null
if ($LASTEXITCODE -ne 0) {
    $tokenFile = @((Join-Path $here '.vercel_deploy_token'), (Join-Path $app '.vercel_deploy_token')) | Where-Object { Test-Path $_ } | Select-Object -First 1
    $tok = if ($tokenFile) { (Get-Content $tokenFile -Raw).Trim() } else { '' }
    if ($tok) {
        Write-Host "  Using saved token from .vercel_deploy_token..." -ForegroundColor Green
        $vercelArgs += @('--token', $tok)
    } else {
        Write-Host "  Sign in with the Vercel account that is a member of the Adinos team." -ForegroundColor Gray
        vercel login
        if ($LASTEXITCODE -ne 0) {
            Write-Host "  Login did not complete. Nothing was deployed." -ForegroundColor Red
            Write-Host "  You can also create a token at https://vercel.com/account/tokens and save it to .vercel_deploy_token." -ForegroundColor Yellow
            Stop-Deploy 1
        }
    }
}

Write-Host ""
Write-Host "  [1/2] Deploying the backend to Vercel..." -ForegroundColor Cyan
vercel @vercelArgs
if ($LASTEXITCODE -ne 0) {
    Write-Host "  Vercel deploy failed (exit $LASTEXITCODE). Cloudflare was not touched. The log above has the details." -ForegroundColor Red
    Stop-Deploy 1
}

# 3. Cloudflare Pages: the page and its files; the API is forwarded to Vercel (see tender_dashboard\cloudflare)
Write-Host ""
Write-Host "  [2/2] Deploying the page to Cloudflare..." -ForegroundColor Cyan
Push-Location (Join-Path $app 'cloudflare')
npm run deploy
$cf = $LASTEXITCODE
Pop-Location

Write-Host ""
if ($cf -eq 0) {
    Write-Host "  Deploy finished. Live at https://tender-radar-3lq.pages.dev (and https://tender-radar-tau.vercel.app)." -ForegroundColor Green
    Stop-Deploy 0
}
Write-Host "  Vercel is live, but the Cloudflare deploy failed (exit $cf). Run 'npm run deploy' in tender_dashboard\cloudflare (wrangler login if asked)." -ForegroundColor Red
Stop-Deploy 1
