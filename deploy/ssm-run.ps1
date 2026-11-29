<#
.SYNOPSIS
  Run a shell script on the server over SSM and print its output.
.EXAMPLE
  .\deploy\ssm-run.ps1 -Script deploy\k3s-install.sh
  .\deploy\ssm-run.ps1 -Command "free -m; df -h /"
#>
param(
    [string]$Script = "",
    [string]$Command = "",
    [string]$Region = "us-east-2",
    [int]$TimeoutSeconds = 900
)

$ErrorActionPreference = "Stop"
$instanceId = aws ec2 describe-instances --region $Region `
    --filters "Name=tag:Name,Values=transit-logger" "Name=instance-state-name,Values=running" `
    --query "Reservations[0].Instances[0].InstanceId" --output text
if (-not $instanceId -or $instanceId -eq "None") { throw "No running transit-logger instance." }

if ($Script) { $body = [IO.File]::ReadAllText((Resolve-Path $Script)) } else { $body = $Command }
$body = $body -replace "`r`n", "`n"
# One command per line breaks heredocs, so ship the whole script as base64 and run it with bash.
$b64 = [Convert]::ToBase64String([Text.Encoding]::UTF8.GetBytes($body))
$commands = @("echo $b64 | base64 -d > /tmp/ssm-run.sh", 'bash /tmp/ssm-run.sh 2>&1 | iconv -c -t ascii; exit ${PIPESTATUS[0]}')
# (iconv strips non-ASCII, which crashes the Windows AWS CLI when printed; the exit code is the script's.)
$paramFile = Join-Path $env:TEMP "transit-ssm-run.json"
[IO.File]::WriteAllText($paramFile, (@{ commands = $commands; executionTimeout = @("$TimeoutSeconds") } | ConvertTo-Json))

$cmdId = aws ssm send-command --region $Region --instance-ids $instanceId `
    --document-name AWS-RunShellScript --parameters "file://$paramFile" `
    --query Command.CommandId --output text
$deadline = (Get-Date).AddSeconds($TimeoutSeconds + 30)
do {
    Start-Sleep -Seconds 3
    $status = aws ssm get-command-invocation --region $Region --command-id $cmdId --instance-id $instanceId `
        --query Status --output text 2>$null
} while ($status -in @("Pending", "InProgress", "Delayed", "") -and (Get-Date) -lt $deadline)

aws ssm get-command-invocation --region $Region --command-id $cmdId --instance-id $instanceId `
    --query StandardOutputContent --output text
Write-Host "[ssm status: $status]"
if ($status -ne "Success") { exit 1 }
