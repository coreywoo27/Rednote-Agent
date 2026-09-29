# encoding: utf-8
# 批量采集脚本:循环执行 爬取 → AI 筛选 → 导出,轮间随机休眠防风控。
#
# 用法:
#   .\run_rounds.ps1                  # 默认跑 10 轮,每轮 10 篇
#   .\run_rounds.ps1 -Rounds 5        # 跑 5 轮
#   .\run_rounds.ps1 -FeedLimit 20    # 每轮 20 篇
#   .\run_rounds.ps1 -OutFile data\train_pairs.jsonl

param(
    [int]$Rounds = 10,
    [int]$FeedLimit = 10,
    [string]$OutFile = "data\train_pairs_new.jsonl",
    [int]$SleepMinSec = 60,
    [int]$SleepMaxSec = 300
)

$ErrorActionPreference = "Continue"
$logFile = "data\run_rounds_$(Get-Date -Format 'yyyyMMdd_HHmmss').log"

function Write-Log {
    param([string]$Message)
    $line = "[$(Get-Date -Format 'yyyy-MM-dd HH:mm:ss')] $Message"
    Write-Host $line
    Add-Content -Path $logFile -Value $line -Encoding UTF8
}

Write-Log "===== 批量采集开始:共 $Rounds 轮,每轮 $FeedLimit 篇 ====="

$consecutiveFailures = 0
$maxConsecutiveFailures = 3

for ($round = 1; $round -le $Rounds; $round++) {
    Write-Log "----- 第 $round/$Rounds 轮开始 -----"

    # 1. 爬取
    Write-Log "[爬取] feed_limit=$FeedLimit"
    & .venv\Scripts\python.exe main.py crawl --feed-limit $FeedLimit 2>&1 | Tee-Object -FilePath $logFile -Append
    if ($LASTEXITCODE -ne 0) {
        Write-Log "[爬取] 失败 (exit=$LASTEXITCODE)"
        $consecutiveFailures++
        if ($consecutiveFailures -ge $maxConsecutiveFailures) {
            Write-Log "连续失败 $consecutiveFailures 次,停止运行。"
            break
        }
        Write-Log "冷却 5 分钟后继续下一轮。"
        Start-Sleep -Seconds 300
        continue
    }

    # 2. AI 筛选(--retry 覆盖上轮网络失败留下的 ai_fail)
    Write-Log "[AI 筛选] retry 模式"
    & .venv\Scripts\python.exe main.py filter --retry 2>&1 | Tee-Object -FilePath $logFile -Append
    # filter 失败不中断:ai_fail 状态可由下一轮 filter --retry 补救

    # 3. 导出
    Write-Log "[导出] $OutFile"
    & .venv\Scripts\python.exe main.py export --out $OutFile 2>&1 | Tee-Object -FilePath $logFile -Append
    if ($LASTEXITCODE -eq 0) {
        $consecutiveFailures = 0
        $total = (Get-Content $OutFile -ErrorAction SilentlyContinue | Measure-Object -Line).Lines
        Write-Log "[导出] 成功,当前累计 $total 条训练对"
    } else {
        $consecutiveFailures++
        Write-Log "[导出] 失败 (exit=$LASTEXITCODE)"
    }

    # 4. 轮间随机休眠(最后一轮不休眠)
    if ($round -lt $Rounds) {
        $sleepSec = Get-Random -Minimum $SleepMinSec -Maximum ($SleepMaxSec + 1)
        Write-Log "休眠 $sleepSec 秒后开始下一轮..."
        Start-Sleep -Seconds $sleepSec
    }
}

Write-Log "===== 批量采集结束 ====="
