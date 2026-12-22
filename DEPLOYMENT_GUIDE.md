# Deployment Guide

How to put GeM Filter Optimizer on the internet. For running it on your own
machine, see the README (Windows launcher, Docker, or dev setup).

For the current status of this work and who does each remaining step, see
[`docs/runbook.html`](docs/runbook.html).

## How it fits together

```
Browser ──► Vercel (React frontend) ──HTTPS──► Oracle Cloud VM ──► GeM
                                                Caddy → API → Chromium
```

The app is split in two because the backend can't run on a serverless host:

- It drives a real Chromium browser to get past GeM's firewall. That's larger
  than Vercel's 250 MB function limit.
- A search takes 6–7 minutes on a new category, past Vercel's 5-minute limit
  on the Hobby plan.
- It keeps a warm browser and result caches between requests, which needs a
  long-running process.

So the **frontend** (static files) goes to Vercel, and the **backend** runs as
a Docker container on a VM.

### Choosing a backend host

The backend needs about **1.5–2 GB of memory** for Chromium and the search.

| Host | Fits? | Notes |
|---|---|---|
| **Oracle Cloud, Always Free** | ✅ Recommended | Up to 24 GB free; pick an India region so GeM sees an Indian IP. |
| Hugging Face Spaces | 💲 Paid only | Docker Spaces now require PRO (about $9/month). |
| Railway, Fly.io, Render 2 GB | 💲 Paid | Work, roughly $5–25/month at this size. |
| Render / Koyeb / Railway free | ❌ | About 512 MB, too small for Chromium. |

> **Unproven:** GeM may refuse traffic from cloud servers. Run a real scan
> from the server (end of section 2 below) before relying on any host.

## 1. Create the Oracle Cloud VM

1. Sign up at <https://signup.cloud.oracle.com>. Choose **India West (Mumbai)**
   or **India South (Hyderabad)** as the home region. It can't be changed
   later, and free resources exist only in the home region. A card is needed
   for verification; Always Free resources aren't charged.
2. Compute → Instances → **Create instance**:
   - Image: Canonical **Ubuntu 24.04**
   - Shape: Ampere **`VM.Standard.A1.Flex`**, **2 OCPUs, 12 GB** memory
   - Networking: defaults, with a public IPv4 address assigned
   - SSH keys: "Generate a key pair for me", and **save the private key**
   - "Out of capacity": switch availability domain or retry later
3. Open the web ports: instance → subnet → **Default Security List** →
   **Add Ingress Rules**. Source `0.0.0.0/0`, protocol TCP, destination ports
   `80,443`.

## 2. Start the backend

SSH in (`ssh -i <private-key> ubuntu@<public-ip>`), then:

```bash
curl -fsSL https://raw.githubusercontent.com/imsky1812/GeM-Filter-Optimizer/main/deploy/oracle/setup.sh -o setup.sh
bash setup.sh
```

[`deploy/oracle/setup.sh`](deploy/oracle/setup.sh) installs Docker, opens
ports 80 and 443 in the VM's own firewall (Oracle's Ubuntu images block them
even when the cloud firewall allows them), clones this repo, and starts
[`deploy/oracle/docker-compose.yml`](deploy/oracle/docker-compose.yml):

- **api**: the backend container from [`backend/Dockerfile`](backend/Dockerfile)
- **caddy**: HTTPS in front of it, with a free certificate for
  `<ip-with-dashes>.sslip.io`, so you don't need to buy a domain. The frontend
  is HTTPS, and browsers block it from calling a plain-HTTP API.

It prints the **backend origin**, e.g. `https://141-148-1-2.sslip.io`.
Check `https://<backend-origin>/api/health`, then run a real category scan to
confirm GeM accepts the server's traffic.

## 3. Deploy the frontend to Vercel

```bash
npm install -g vercel
vercel login
cd frontend
vercel link            # first time only
vercel deploy -y --build-env VITE_API_ORIGIN=https://<backend-origin>
```

`VITE_API_ORIGIN` is read at build time; without it the frontend calls `/api`
on its own domain, which only works when the backend serves the frontend
(local and single-container setups). `vercel deploy` makes a **preview**; add
`--prod` for production.

For automatic deploys on every push, connect the GitHub repo in the Vercel
dashboard, set the project's **Root Directory** to `frontend`, and add
`VITE_API_ORIGIN` under **Environment Variables**.

## 4. Allow the frontend to call the backend

On the VM, re-run the setup with the Vercel address:

```bash
bash setup.sh https://<your-site>.vercel.app
```

That sets `ALLOWED_ORIGINS` (CORS). Several origins can be given
comma-separated, e.g. a preview and the production domain.

## Updating

- **Backend:** re-run `bash setup.sh <origins>` on the VM. It pulls the latest
  code and rebuilds.
- **Frontend:** `vercel deploy` again, or push to GitHub if the repo is
  connected.

## Good to know

- **Long searches are jobs.** The frontend starts a search with
  `POST /api/chain-hunt/jobs` and polls `GET /api/chain-hunt/jobs/{id}` every
  3 seconds, so no proxy can time out a 7-minute request.
- **One worker only.** The browser, its page pool and the caches live in one
  process; more workers multiply memory use and the request bursts GeM
  throttles.
- **Restarts lose running searches** and the result caches. The page reports
  a lost search; run it again.
- **Memory:** if the server runs out of memory, give the VM more (up to 4
  OCPUs / 24 GB stays within Always Free).
