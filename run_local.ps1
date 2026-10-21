# 本机定时更新流水线：抓取 -> CF 优选复制 -> 本地测速(墙内可达) -> git push 回仓库
# 用管理员 PowerShell 运行一次 setup 后，由 Windows 计划任务每 6 小时自动执行。
# 前置：仓库目录下需有 mihomo.exe（内核）、ips.csv 会由 cfst 生成
$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot

$cfst  = Join-Path $PSScriptRoot "cfst\cfst.exe"
$keep  = if ($env:KEEP) { $env:KEEP } else { 50 }

Write-Host "==> 1/5 抓取源订阅并合并"
python scripts/fetch_and_merge.py

if (Test-Path $cfst) {
  Write-Host "==> 2/5 本机优选 Cloudflare IP"
  Push-Location (Split-Path $cfst)
  # 直连测 CF 边缘延迟，取最快的 26 个
  & $cfst -dd -p 26 -o (Join-Path $PSScriptRoot "ips.csv")
  Pop-Location
} else {
  Write-Host "==> 2/5 跳过 cfst（未找到 $cfst），复用现有 ips.csv"
}

Write-Host "==> 3/5 CF 节点复制绑定优选 IP"
python scripts/expand_cf.py 20

Write-Host "==> 4/5 本地测速（墙内可达优先）"
$env:NODES_FILE = "work/candidates.yaml"
$env:URIS_FILE  = "work/cand-uris.json"
$env:TOP_K      = "60"
$env:KEEP       = "$keep"
$env:MIHOMO     = Join-Path $PSScriptRoot "mihomo.exe"
python scripts/speedtest.py

Write-Host "==> 5/5 推送到 GitHub"
git add output/clash.yaml output/v2ray.txt output/report.md 2>$null
if (git diff --cached --quiet) {
  Write-Host "无变化，跳过推送"
} else {
  git commit -m "local update: $(Get-Date -Format 'yyyy-MM-dd HH:mm')"
  git push
  Write-Host "已推送，客户端订阅链接内容已更新为墙内可达版"
}
