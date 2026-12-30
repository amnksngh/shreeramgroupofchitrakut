# Publish Bhoomi at shreeramgroupofchitrakut.com

## Current status

Deployment files are prepared; **the application is not yet live on this domain**. A running host and authenticated Cloudflare configuration are still required.

Public DNS checked on 15 September 2026:

- Nameservers: `indie.ns.cloudflare.com` and `malcolm.ns.cloudflare.com`.
- No apex IPv4 record was returned.
- `sandbox.shreeramgroupofchitrakut.com` was not configured.

The requested address for **both stages** is:

**https://shreeramgroupofchitrakut.com**

No sandbox subdomain is required. Sandbox and production run sequentially at this same address, using distinct database volumes and credentials.

## What Cloudflare and the server each do

```text
Desktop/mobile browser
  -> HTTPS shreeramgroupofchitrakut.com
  -> Cloudflare
  -> authenticated Cloudflare Tunnel
  -> Docker web service (FastAPI + frontend)
  -> persistent SQLite volume (including uploaded photos)
```

DNS is the address, not the machine running the app. This existing application needs a Python host and a persistent disk; uploading only its frontend to static hosting would not run the backend.

For an always-on pilot, provision a small Ubuntu 24.04 LTS server with about 2 GB RAM and persistent disk. This is a starting engineering allocation, not a load-tested capacity promise. Alternatively, the same Docker setup can run on an always-on computer for temporary testing, but it stops being available when that computer sleeps, disconnects, or shuts down.

Cloudflare Tunnel uses outbound connections; the supplied Compose file publishes **no inbound web port** on the server. It does not require a public origin certificate or a manual A record. See [Cloudflare Tunnel setup](https://developers.cloudflare.com/tunnel/get-started/).

## 1. Prepare the host

1. Create the host in your preferred hosting account. No server has been purchased by this task.
2. Install Docker Engine and the Compose plugin using [Docker's official Ubuntu instructions](https://docs.docker.com/engine/install/ubuntu/).
3. Transfer the supplied `bhoomi-deployment.tar.gz` archive to the host and extract it into a dedicated directory, e.g. `/opt/bhoomi`. The archive excludes `.env` secrets, the local demo database, uploads, caches, and virtual environments.
4. Run the remaining commands from the extracted project root. Use an account authorized to run Docker; prepend `sudo` where your host requires it.

Do not expose the existing local `DEMO_MODE=true` database as the public sandbox. The public configuration boots an empty workspace with a unique master account; testers can create fictional listings and their own user accounts.

## 2. Create the Cloudflare tunnel

In the [Cloudflare dashboard](https://dash.cloudflare.com/):

1. Select the account containing `shreeramgroupofchitrakut.com`.
2. Open **Networking → Tunnels → Create Tunnel**. Depending on dashboard version this may appear under **Zero Trust → Networks → Connectors / Tunnels**.
3. Name the tunnel `bhoomi-web`.
4. Select the Docker connector instructions. Copy only the **tunnel token** from the provided command into the hidden prompt in step 3 below. Do not paste it into chat or commit it to source control.

The tunnel is dedicated to this application. The supplied Compose service runs the connector, so do not also install a second connector from the dashboard command on the same host.

## 3. Generate the sandbox configuration

Use your actual owner login email in place of `YOUR_EMAIL`:

```bash
python3 scripts/prepare-deployment.py sandbox \
  --owner-email YOUR_EMAIL \
  --cloudflared-image cloudflare/cloudflared:2026.9.1
```

The script prompts privately for the tunnel token and creates `.env.sandbox` with file mode `0600`. It generates a unique random `BOOTSTRAP_PASSWORD` without printing it to logs. Save that password from the private file in your password manager. Never run `docker compose config` in a shared log without `--quiet`, because expanded config can reveal environment credentials.

The Cloudflare image tag was verified against the [official 2026.9.1 release](https://github.com/cloudflare/cloudflared/releases/tag/2026.9.1). It is pinned by version, not digest. Review and test newer tags before upgrades.

## 4. Start the app and tunnel

```bash
docker compose --env-file .env.sandbox -f deploy/compose.cloudflare.yaml config --quiet
docker compose --env-file .env.sandbox -f deploy/compose.cloudflare.yaml up -d --build
docker compose --env-file .env.sandbox -f deploy/compose.cloudflare.yaml ps
```

The web health check must pass before the connector starts. Inspect errors with:

```bash
docker compose --env-file .env.sandbox -f deploy/compose.cloudflare.yaml logs --tail=80 web tunnel
```

The app uses:

- `APP_ENV=sandbox` (visible SANDBOX label, no-index headers, no-store caching).
- `DEMO_MODE=false` (no shared demo sign-in or seeded public passwords).
- `COOKIE_SECURE=true`.
- `APP_ORIGIN=https://shreeramgroupofchitrakut.com`.
- Dedicated Docker volume `bhoomi-sandbox-data`.

App startup refuses public deployment if secure settings are missing or the database contains the known shared demo password. Existing local demo data is unaffected.

## 5. Publish the exact hostname

Once the tunnel is **Healthy**, add a **Published application route**:

| Setting | Value |
| --- | --- |
| Subdomain | Leave empty (root domain) |
| Domain | `shreeramgroupofchitrakut.com` |
| Type | `HTTP` |
| Service URL | `web:8000` (equivalently `http://web:8000`) |

`web` is the Docker service name. Do **not** use `localhost:8000` in this connector, because `localhost` would point at the connector container itself.

Cloudflare's route workflow normally creates the DNS record. If a manual record is required, use the actual tunnel UUID:

| Type | Name | Target | Proxy |
| --- | --- | --- | --- |
| CNAME | `@` | `<actual-tunnel-uuid>.cfargotunnel.com` | Proxied |

Do not create an A record pointing at `127.0.0.1` or your computer's private IP. If a conflicting root record already exists by setup time, inspect it before replacing anything. Leave MX/TXT email records unchanged.

Enable Cloudflare's **Always Use HTTPS** for this application after its edge certificate is active. The final login address must be HTTPS for secure sessions and GPS. Leave this app out of any “Cache Everything” rules; authenticated API responses and uploaded photos use `Cache-Control: no-store`.

Optional during private review: create a Cloudflare Access self-hosted application for this hostname and allow only named tester emails through one-time PIN. This is an additional gate, separate from app roles and login. See [Access self-hosted applications](https://developers.cloudflare.com/cloudflare-one/access-controls/applications/http-apps/self-hosted-public-app/). Add only approved testers; no policy has been created by this task.

## 6. Verify the live sandbox

- Open **https://shreeramgroupofchitrakut.com** on desktop and phone.
- Confirm the SANDBOX label and absence of Admin demo / Sales demo buttons.
- Sign in using `BOOTSTRAP_EMAIL` and its unique password; create an admin and sales user in Team & access.
- Create a fictional listing with an uploaded image and manually entered coordinates.
- Reload and verify persistence; test image visibility from the linked property-owner account.
- Allow GPS in your phone browser and verify Current location (only while actually at the intended test location).
- Submit an above-minimum quote and verify approval, then exercise settlement/allocation with fictional amounts.
- Restart the web service and confirm records/photos persist.

Use fake buyer information and test amounts in the sandbox. No banking transfer is implemented.

## 7. Backups

Uploaded images are inside SQLite and are included in its snapshot. The script uses SQLite's backup API and validates the result rather than copying a changing database file.

```bash
mkdir -p backups
chmod 700 backups
docker compose --env-file .env.sandbox -f deploy/compose.cloudflare.yaml exec -T web \
  python scripts/backup-database.py /tmp/bhoomi-sandbox-snapshot.db
docker compose --env-file .env.sandbox -f deploy/compose.cloudflare.yaml cp \
  web:/tmp/bhoomi-sandbox-snapshot.db backups/bhoomi-sandbox-snapshot.db
chmod 600 backups/bhoomi-sandbox-snapshot.db
```

Use a new dated filename for every snapshot; the backup script refuses overwrites. Copy snapshots to a private off-server backup location and test restoration before production. No recurring backup schedule or cloud backup account has been configured yet.

## 8. Move to production at the SAME address

1. Agree the commission/reserve rules and production readiness items in README.md. Going live at the domain does not by itself complete those business integrations.
2. Back up the sandbox. Keep its volume; do not reuse or delete it.
3. Generate `.env.production` with a new random owner password, using the same dedicated tunnel token and hostname:

   ```bash
   python3 scripts/prepare-deployment.py production \
     --owner-email YOUR_EMAIL \
     --cloudflared-image cloudflare/cloudflared:2026.9.1
   docker compose --env-file .env.production -f deploy/compose.cloudflare.yaml up -d --build web
   docker compose --env-file .env.production -f deploy/compose.cloudflare.yaml ps
   ```

4. Wait for the production web service to be healthy. It uses `bhoomi-production-data`, starting empty; it does not copy test users, sessions, listings, or images.
5. Stop the sandbox connector **before** starting the production connector:

   ```bash
   docker compose --env-file .env.sandbox -f deploy/compose.cloudflare.yaml stop tunnel
   docker compose --env-file .env.production -f deploy/compose.cloudflare.yaml up -d tunnel
   ```

   Do not run sandbox and production connectors simultaneously under the same tunnel token, as requests could be sent to either database. A short maintenance window is expected.

6. Verify the same HTTPS address now has no SANDBOX badge, requires the production credentials, and contains the intended clean data. The sandbox browser session is not valid in the production database.
7. Create production users and re-enter verified business data. If selected sandbox records are intentionally needed, perform a reviewed data migration; do not copy the whole sandbox database.

**DNS stays unchanged.** Only the active connector/environment changes. Before any real production writes, rollback is to stop the production connector and restart the sandbox connector. After real writes begin, plan data recovery explicitly rather than redirecting users to stale test data.

## What remains unperformed

- Server provisioning / billing decision.
- Cloudflare account login, tunnel creation, route/DNS changes, and optional tester Access policy.
- Container build/run on the target host (Docker is unavailable in the current editing environment).
- Public HTTPS and phone GPS verification at the custom domain.
- Production integrations and readiness decisions listed in README.md.

No credentials, hosting purchase, or DNS mutation has been performed during preparation.
