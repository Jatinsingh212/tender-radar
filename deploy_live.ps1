# Deploy Tender Radar: the page, the API and the data all run on Vercel (account jatinsingh212 since 2026-12-26)
#   ->  https://tender-radar-tau.vercel.app
# Then the page is deployed to Cloudflare, which forwards the API to Vercel  ->  https://tender-radar-india.pages.dev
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
Write-Host "  Tender Radar - production deploy (Vercel)" -ForegroundColor Cyan

# 1. Seed snapshot: public tender data only, used by Vercel if it has no saved database yet
Write-Host "  Preparing seed snapshot (make_seed.py)..." -ForegroundColor Gray
$py = Join-Path $here '.venv\Scripts\python.exe'
if (-not (Test-Path $py)) { $py = 'python' }
& $py make_seed.py

# 2. Vercel: this app has its own sign-in folder, so the PC's normal Vercel sign-in (adinos) stays as it is.
#    Use that sign-in if it works, else a saved token, else a browser login
$team = 'jatin-singhs-projects-e696f950'
$login = Join-Path $HOME '.vercel-jatinsingh212'
$vercelArgs = @('--global-config', $login, '--prod', '--yes', '--scope', $team)
vercel --global-config $login project ls --scope $team 2>&1 | Out-Null
if ($LASTEXITCODE -ne 0) {
    $tokenFile = @((Join-Path $here '.vercel_deploy_token'), (Join-Path $app '.vercel_deploy_token')) | Where-Object { Test-Path $_ } | Select-Object -First 1
    $tok = if ($tokenFile) { (Get-Content $tokenFile -Raw).Trim() } else { '' }
    if ($tok) {
        Write-Host "  Using saved token from .vercel_deploy_token..." -ForegroundColor Green
        $vercelArgs += @('--token', $tok)
    } else {
        Write-Host "  Sign in with the Vercel account jatinsingh212." -ForegroundColor Gray
        vercel login --global-config $login
        if ($LASTEXITCODE -ne 0) {
            Write-Host "  Login did not complete. Nothing was deployed." -ForegroundColor Red
            Write-Host "  You can also create a token at https://vercel.com/account/tokens and save it to .vercel_deploy_token." -ForegroundColor Yellow
            Stop-Deploy 1
        }
    }
}

# 3. A blocked account refuses every deploy (adinos, 2026-12-25), so look before uploading
Write-Host "  Checking that the Vercel account is not blocked..." -ForegroundColor Gray
$block = $null
try {
    $info = (vercel --global-config $login api "/v2/teams?limit=100" --raw | Out-String | ConvertFrom-Json)
    $block = ($info.teams | Where-Object { $_.slug -eq $team }).softBlock
} catch { Write-Host "  Could not read the account state; going on." -ForegroundColor Yellow }
if ($block) {
    Write-Host "  Vercel has blocked this account ($($block.reason), $($block.blockedDueToOverageType)). Nothing was deployed." -ForegroundColor Red
    Stop-Deploy 1
}
Write-Host "  Usage against the free limits: https://vercel.com/$team/~/usage" -ForegroundColor Gray

Write-Host ""
Write-Host "  Deploying to Vercel..." -ForegroundColor Cyan
vercel @vercelArgs
if ($LASTEXITCODE -ne 0) {
    Write-Host "  Vercel deploy failed (exit $LASTEXITCODE). The log above has the details." -ForegroundColor Red
    Stop-Deploy 1
}

# 4. Cloudflare: the same page on a second address. Vercel goes first, so the page never calls an API that is not there yet
Write-Host ""
Write-Host "  Deploying the page to Cloudflare..." -ForegroundColor Cyan
Set-Location (Join-Path $app 'cloudflare')
npm run deploy
if ($LASTEXITCODE -ne 0) {
    Write-Host "  Vercel is updated, but the Cloudflare deploy failed (exit $LASTEXITCODE): that address still shows the old page." -ForegroundColor Red
    Stop-Deploy 1
}

Write-Host ""
Write-Host "  Deploy finished. Live at https://tender-radar-tau.vercel.app and https://tender-radar-india.pages.dev." -ForegroundColor Green
Stop-Deploy 0
