# Phase 3 plan: k3s on the existing EC2 instance

Status: **applied 2026-11-28** (t4g.small + swap chosen). Redeploy with:

```
bash deploy/push-image.sh          # build arm64, push to ECR tagged with the commit
.\deploy\k8s-deploy.ps1            # apply deploy/k8s/*.yaml with that image
.\deploy\ssm-run.ps1 -Command "k3s kubectl -n transit get pods,jobs"
```

Scripts: `deploy/swap.sh`, `deploy/k3s-install.sh` (pinned k3s v1.37.2+k3s1 and
ecr-credential-provider v1.37.0, checksum-verified), `deploy/k8s-apply.sh`.

## What runs where

| Piece | Where | Why |
|---|---|---|
| Logger + uploader + static archiver | stay on **systemd**, for now | They are the only irreplaceable part: a missed hour of data is gone forever. Move them into k8s later, running both side by side for a day before switching off systemd. |
| Postgres | k3s **StatefulSet** with a 5 Gi local-path volume (`deploy/k8s/postgres.yaml`) | Stable name and a disk that survives pod restarts. |
| Daily scoring | k3s **CronJob** at 00:40 UTC (`deploy/k8s/pipeline-cronjob.yaml`) | Runs `pipeline.daily --from-s3` for yesterday, retries twice, never two at once. |
| Images | **ECR**, the AWS container registry (allowed by the org policy; checked 2026-11-28) | The standard way to ship images to AWS. Built for **arm64**, since the instance is Graviton. |
| Live page + Redis | later (Phase 5) | Nothing to serve until the scoreboard has a few weeks of days. |

## Memory budget (why the instance has to grow)

Measured on a full day (2026-11-28, 21.7 M trip-update rows):

- The daily job peaks at **~0.9 GB** with 300k-row chunks; it was 23.7 GB before the streaming fixes.
- k3s itself (single node, Traefik disabled) uses about **0.4–0.6 GB**.
- Postgres needs about **0.15–0.3 GB**.
- The OS, SSM agent and logger use about **0.25 GB**.

That totals **~1.8–2.0 GB at the nightly peak**, ~1 GB the rest of the day.

| Option | RAM | ≈ $/month (us-east-2 on-demand, check the AWS price page) | Verdict |
|---|---|---|---|
| t4g.micro (today) | 1 GB | ~$6 | Can't run k3s + Postgres. |
| **t4g.small + 2 GB swap file** | 2 GB | ~$12 | **Recommended.** Fits except at the nightly peak, where swap absorbs the overflow. A batch job at 00:40 can afford to be a bit slower. |
| t4g.medium | 4 GB | ~$25 | Comfortable, but roughly doubles the bill. The $100 credits would last about 4 months instead of about 7. |

The budget alert is $11 today, so it would need to rise to about $20 with t4g.small.

**Resizing stops the instance for ~2–3 minutes**, leaving a small gap in the
archive. Do it at night, when few buses run. `tools/coverage.py` will show
the gap.

## Steps (after approval)

1. Resize to the chosen type, add a 2 GB swap file, and raise the budget alert.
2. Install k3s over SSM: `--disable traefik`, `--write-kubeconfig-mode 600`.
3. IAM role additions:
   - `s3:GetObject` on `raw/*` (`deploy/iam-s3-read-policy.json`)
   - ECR read (`AmazonEC2ContainerRegistryReadOnly`)
4. Create the ECR repos `transit-pipeline` and `transit-logger`. Build `linux/arm64`
   images with `docker buildx` and push them, tagged with the git commit.
5. Let k3s pull from ECR using Kubernetes' official `ecr-credential-provider`
   (a kubelet plugin). ECR passwords expire every 12 h, so a static pull secret
   would break.
6. Generate a random DB password and store it in SSM Parameter Store
   (`/transit-logger/db-password`). Create the `transit-db` Secret from it, so
   it never touches git or the laptop disk.
7. Apply `namespace.yaml`, `postgres.yaml` and `pipeline-cronjob.yaml`. Trigger the
   job once by hand (`kubectl create job --from=cronjob/daily-score`) and check
   that the scoreboard view has the day.
