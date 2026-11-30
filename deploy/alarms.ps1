<#
.SYNOPSIS
  Email alerts when data collection or the nightly job stops (idempotent).
.EXAMPLE
  .\deploy\alarms.ps1 -Email you@example.com
.NOTES
  - "logger stopped": the uploader (every 10 min) reports how many snapshots it moved.
    Alarm if 30 min pass with none, or with no report at all (server down).
  - "daily job missing": the nightly job reports each day it loads. Alarm if 26 h
    pass without one (the job runs every 24 h, plus slack for a slow run).
  AWS emails a confirmation link the first time; alerts only arrive after you click it.
  Cost: 2 custom metrics (~$0.60/month); the alarms are within the free 10.
#>
param(
    [Parameter(Mandatory)][string]$Email,
    [string]$Region = "us-east-2"
)

$ErrorActionPreference = "Stop"
$account = aws sts get-caller-identity --query Account --output text

# 1. Topic + email subscription.
$topic = aws sns create-topic --region $Region --name transit-alerts --query TopicArn --output text
# Subscribing the same address again is a no-op, so no need to check first.
$sub = aws sns subscribe --region $Region --topic-arn $topic --protocol email --notification-endpoint $Email `
    --query SubscriptionArn --output text
if ($sub -match "pending") { Write-Host "Click the confirmation link AWS emailed to $Email; alerts start after that." }

# 2. Let the instance (uploader + pods) publish metrics, only into the Transit namespace.
$policy = @{
    Version = "2012-10-17"
    Statement = @(@{
        Sid = "PutTransitMetrics"; Effect = "Allow"; Action = "cloudwatch:PutMetricData"; Resource = "*"
        Condition = @{ StringEquals = @{ "cloudwatch:namespace" = "Transit" } }
    })
}
$pf = Join-Path $env:TEMP "transit-metrics-policy.json"
[IO.File]::WriteAllText($pf, ($policy | ConvertTo-Json -Depth 6))
aws iam put-role-policy --role-name transit-logger-role --policy-name put-transit-metrics --policy-document "file://$pf"

# 3. Alarms. Missing data counts as breaching: silence is exactly the failure we want to catch.
function Set-Alarm($name, $desc, $metric, $period, $periods) {
    aws cloudwatch put-metric-alarm --region $Region --alarm-name $name --alarm-description $desc `
        --namespace Transit --metric-name $metric --statistic Sum --period $period `
        --evaluation-periods $periods --datapoints-to-alarm $periods --threshold 1 `
        --comparison-operator LessThanThreshold --treat-missing-data breaching `
        --alarm-actions $topic --ok-actions $topic
    Write-Host "alarm $name set"
}
Set-Alarm "transit-logger-stopped" "No snapshots uploaded to S3 for 30 min: logger or server is down. Run deploy/status.ps1." `
    SnapshotsUploaded 600 3
Set-Alarm "transit-daily-job-missing" "No day loaded into Postgres for 26 h: check k3s kubectl -n transit get jobs." `
    DaysLoaded 3600 26
