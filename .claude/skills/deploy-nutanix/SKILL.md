---
name: deploy-nutanix
description: Deploy or update TaskFlow on the Ubuntu VM running on the company Nutanix cluster, and verify the deployment. Use for any deploy/release/rollback task.
---

# Deploy to the Nutanix VM

Prereqs: VM exists and was bootstrapped with `deploy/cloud-init.yaml` (Docker installed); you can `ssh <user>@<vm-ip>`. Full first-time setup is in `docs/DEPLOY_NUTANIX.md`.

Update an existing deployment (the exact steps, the first update from v1.0 included, are in `docs/DEPLOY_NUTANIX.md`, "Update and roll back"; follow them there):
1. Make sure `main` is green in CI and the release commit is tagged: `git tag vX.Y.Z && git push origin vX.Y.Z` (human step).
2. Snapshot the VM in Prism (human step), then on the VM, in `/opt/taskflow`: `./deploy/backup.sh` and `./deploy/deploy.sh vX.Y.Z`. Without a tag the script deploys the newest `main`.
3. The script checks out that release, rebuilds, restarts, then polls `http://localhost/api/health` until `{"status":"ok","database":"ok"}`.
4. Smoke test from your laptop: `curl http://<vm-ip>/api/health` and open `http://<vm-ip>/` and `http://<vm-ip>/docs`.
5. Rollback: `./deploy/deploy.sh <older-tag>` only if no migration lies between the two releases; otherwise restore the snapshot. Migrations are forward-only in prod — if a migration must be undone, write a new one.

Never put secrets in the repo. The VM's `/opt/taskflow/.env` is the only place real values live.
