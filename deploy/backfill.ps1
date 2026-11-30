<#
.SYNOPSIS
  Score and load a range of past days on the cluster, one day at a time.
.EXAMPLE
  .\deploy\backfill.ps1 2026-11-23..2026-11-27
  .\deploy\backfill.ps1 2026-12-01 2026-12-03
.NOTES
  Runs as a one-off Job built from the daily CronJob (same image, env, limits),
  so it can never run with different settings than the nightly job. About 10 min
  per day on a t4g.small; rerunning a day replaces it.
#>
param([Parameter(Mandatory, ValueFromRemainingArguments)][string[]]$Days)

$ErrorActionPreference = "Stop"
foreach ($d in $Days) { if ($d -notmatch '^\d{4}-\d{2}-\d{2}(\.\.\d{4}-\d{2}-\d{2})?$') { throw "bad day: $d" } }
$argsJson = (@("--from-s3") + $Days | ForEach-Object { '"' + $_ + '"' }) -join ","
$name = "backfill-" + (Get-Date -Format "MMdd-HHmmss")
# Copy the CronJob's pod template into a Job, swap in our args, lift the 1 h deadline.
$script = @"
set -euo pipefail
K="k3s kubectl -n transit"
`$K get cronjob daily-score -o json | python3 -c '
import json, sys
cj = json.load(sys.stdin)
spec = cj["spec"]["jobTemplate"]["spec"]
spec["template"]["spec"]["containers"][0]["args"] = [$argsJson]
spec["activeDeadlineSeconds"] = 6 * 3600
spec["backoffLimit"] = 0
print(json.dumps({"apiVersion": "batch/v1", "kind": "Job",
                  "metadata": {"name": "$name", "namespace": "transit"}, "spec": spec}))
' | `$K apply -f -
echo "started job $name; follow with: k3s kubectl -n transit logs -f job/$name"
"@
$tmp = Join-Path $env:TEMP "transit-backfill.sh"
[IO.File]::WriteAllText($tmp, $script)
& (Join-Path $PSScriptRoot "ssm-run.ps1") -Script $tmp
