# Daily job for the laptop (Windows PowerShell 5.1).
#   1) scrape + process + history + infographic   (needs an Iranian IP: runs here)
#   2) push ONLY the small infographic files to GitHub; the GitHub Action posts them to Telegram
$ErrorActionPreference = "Continue"
$project = "D:\projects\divar-sadra-apartment-tracker"
Set-Location $project
$env:PYTHONUTF8 = "1"
New-Item -ItemType Directory -Force -Path logs | Out-Null
$log = "logs\daily_$(Get-Date -Format yyyy-MM-dd).log"
Start-Transcript -Path $log -Append | Out-Null

py scripts\run_daily.py --scrape --max-scrolls 150 --channel "@your_channel"
if ($LASTEXITCODE -ne 0) {
    Write-Host "Pipeline failed (exit $LASTEXITCODE) - nothing pushed."
    Stop-Transcript | Out-Null
    exit $LASTEXITCODE
}

git add outputs/infographics/latest_sadra.png outputs/infographics/latest_sadra.txt outputs/infographics/latest_sadra_report.txt outputs/infographics/latest_sadra.json
git diff --cached --quiet
if ($LASTEXITCODE -ne 0) {
    git commit -m "daily infographic $(Get-Date -Format yyyy-MM-dd)"
    git pull --rebase --autostash
    git push
} else {
    Write-Host "No new infographic to push."
}
Stop-Transcript | Out-Null
