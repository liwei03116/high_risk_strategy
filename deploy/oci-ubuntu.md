# Deploy to an Oracle Cloud Ubuntu instance

This deployment uses Docker Compose. The dashboard is bound to the instance's
loopback interface on port 8080; the API is only reachable by the web container.
Access the dashboard through an SSH tunnel. No web ports need to be opened in
the OCI security list or Ubuntu firewall.

## 1. Prepare the instance

Allow SSH (TCP 22) in the OCI network security rules, preferably only from your
current public IP. Do not add inbound rules for ports 8000 or 8080. The instance
needs outbound HTTPS/WSS access to the configured exchange public market-data
endpoints for REST scanning and WebSocket trend alerts.

On the Ubuntu instance:

```bash
sudo apt update
sudo apt install -y docker.io docker-compose-v2 unzip
sudo systemctl enable --now docker
docker compose version
```

### Outbound network dependencies for the trend-watch layer

The backend runs one public, unauthenticated WebSocket stream for each of
Binance USDⓈ-M, Bybit Linear, and OKX Swap. Docker and the Ubuntu OS do not
need an inbound listener for these connections.

Allow outbound TCP to the following public endpoints:

| Exchange | Connection | Host | Port |
| --- | --- | --- | --- |
| Binance USDⓈ-M | WebSocket | `fstream.binance.com` | 443 |
| Bybit Linear | WebSocket | `stream.bybit.com` | 443 |
| OKX Swap | WebSocket | `ws.okx.com` | 8443 |
| Binance / Bybit / OKX | REST market data | `fapi.binance.com`, `api.bybit.com`, `www.okx.com` | 443 |

The OCI security list or network security group should permit established
outbound traffic and DNS. A restrictive Ubuntu `ufw` configuration must also
allow outbound TCP/DNS. Do not open inbound ports 8000 or 8080 for this layer;
the dashboard remains reachable only through the SSH tunnel.

The backend image installs `websockets>=12,<18` from
`backend/requirements.txt`; no extra host-side Python or WebSocket package is
required. Bybit and OKX subscriptions are refreshed every 60 seconds, while the
Binance all-market aggregate-trade stream is reconnected daily and after errors.
The backend retries disconnected streams independently with exponential backoff
and exposes freshness/errors through `/api/sources` and `/api/health`.

## 2. Upload and configure the application

From the project directory on your computer, upload the deployment archive:

```powershell
scp -i "C:\path\to\your-oci-key.key" .\oci-deploy.zip ubuntu@YOUR_INSTANCE_IP:/tmp/oci-deploy.zip
```

On the instance:

```bash
sudo mkdir -p /opt/crypto-early-warning
sudo chown "$USER:$USER" /opt/crypto-early-warning
unzip /tmp/oci-deploy.zip -d /opt/crypto-early-warning
cd /opt/crypto-early-warning
cp .env.example .env
nano .env
```

Set the Telegram token and chat ID in `.env`, or leave both values empty to
disable Telegram notifications. Do not upload a real `.env` file in the
deployment archive.

If you want to migrate the existing local SQLite data, copy its `alerts.db`
into `/opt/crypto-early-warning/data/alerts.db` before starting the services.
The deployment archive intentionally does not include local database files.

## 3. Start and check the services

```bash
cd /opt/crypto-early-warning
mkdir -p data
sudo docker compose up -d --build
sudo docker compose ps
sudo docker compose logs --tail=100
curl http://127.0.0.1:8080/api/health
```

To verify the three trend WebSockets and their provider health, run:

```bash
curl -s http://127.0.0.1:8080/api/sources | python3 -m json.tool
curl -s http://127.0.0.1:8080/api/health | python3 -m json.tool
sudo docker compose logs --tail=200 backend
```

The `market` entries should include `binance-usdm`, `bybit-linear`, and
`okx-swap`, plus `binance-usdm-trades`, `bybit-linear-trades`, and
`okx-swap-trades` for the WebSocket health. A healthy stream has no `error`
and a `freshness` of `fresh`.
Unknown or stale status usually means outbound WSS access, DNS, exchange
availability, or the exchange-specific subscription format needs investigation.
Each stream reconnects independently, so one venue may remain unavailable
without stopping the other venues or the REST scanner.

## 4. Open the dashboard through SSH

Keep this command running on your computer:

```powershell
ssh -i "C:\path\to\your-oci-key.key" -L 8080:127.0.0.1:8080 ubuntu@YOUR_INSTANCE_IP
```

Then open `http://localhost:8080` in your browser. The SSH tunnel encrypts
traffic; the dashboard is not exposed directly to the public internet.

## Updating from a deployment ZIP

Create/download the latest `oci-deploy.zip` from the project, then upload it
from PowerShell:

```powershell
scp -i "C:\path\to\your-oci-key.key" .\oci-deploy.zip ubuntu@YOUR_INSTANCE_IP:/tmp/oci-deploy.zip
```

On the instance, back up the runtime configuration and database, extract the
new source to a temporary directory, and copy it over the existing deployment:

```bash
cd /opt/crypto-early-warning
mkdir -p "$HOME/crypto-early-warning-backup"
cp -a .env data "$HOME/crypto-early-warning-backup/"
mkdir -p /tmp/crypto-early-warning-update
unzip -o /tmp/oci-deploy.zip -d /tmp/crypto-early-warning-update
sudo cp -a /tmp/crypto-early-warning-update/. /opt/crypto-early-warning/
cd /opt/crypto-early-warning
sudo docker compose up -d --build
sudo docker compose ps
sudo docker compose logs --tail=100
```

The ZIP intentionally contains neither `.env` nor `data/`, so the existing
Telegram configuration and SQLite database remain in place. Keep the backup
until the updated dashboard and API are verified. Repeat the upload, extract,
copy, and Compose commands for future ZIP updates.
