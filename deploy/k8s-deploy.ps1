<#
.SYNOPSIS
  Ship deploy/k8s/*.yaml to the server and apply them, with the pipeline image set.
.EXAMPLE
  .\deploy\k8s-deploy.ps1                 # image tagged with the current commit
  .\deploy\k8s-deploy.ps1 -Tag 8891367
#>
param([string]$Tag = "")

$ErrorActionPreference = "Stop"
if (-not $Tag) { $Tag = git rev-parse --short HEAD }
$image = "088668667830.dkr.ecr.us-east-2.amazonaws.com/transit-pipeline:$Tag"
$found = aws ecr describe-images --region us-east-2 --repository-name transit-pipeline `
    --image-ids imageTag=$Tag --query "imageDetails[0].imageTags[0]" --output text 2>$null
if ($found -ne $Tag) { throw "No image $image in ECR; run deploy/push-image.sh first." }

# One script: write each manifest from base64, then run k8s-apply.sh.
$lines = @("set -e", "mkdir -p /tmp/transit-k8s")
foreach ($f in Get-ChildItem (Join-Path $PSScriptRoot "k8s") -Filter *.yaml) {
    $b64 = [Convert]::ToBase64String([IO.File]::ReadAllBytes($f.FullName))
    $lines += "echo $b64 | base64 -d > /tmp/transit-k8s/$($f.Name)"
}
$lines += "export IMAGE=$image"
$lines += [IO.File]::ReadAllText((Join-Path $PSScriptRoot "k8s-apply.sh"))
$tmp = Join-Path $env:TEMP "transit-k8s-deploy.sh"
[IO.File]::WriteAllText($tmp, ($lines -join "`n"))
& (Join-Path $PSScriptRoot "ssm-run.ps1") -Script $tmp -TimeoutSeconds 300
