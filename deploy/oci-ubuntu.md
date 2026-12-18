# Deploy to an Oracle Cloud Ubuntu instance

This deployment uses Docker Compose. The dashboard is bound to the instance's
loopback interface on port 8080; the API is only reachable by the web container.
Access the dashboard through an SSH tunnel. No web ports need to be opened in
the OCI security list or Ubuntu firewall.

## 1. Prepare the instance

Allow SSH (TCP 22) in the OCI network security rules, preferably only from your
current public IP. Do not add inbound rules for ports 8000 or 8080.

On the Ubuntu instance:

```bash
sudo apt update
sudo apt install -y docker.io docker-compose-v2 unzip
sudo systemctl enable --now docker
docker compose version
```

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

## 4. Open the dashboard through SSH

Keep this command running on your computer:

```powershell
ssh -i "C:\path\to\your-oci-key.key" -L 8080:127.0.0.1:8080 ubuntu@YOUR_INSTANCE_IP
```

Then open `http://localhost:8080` in your browser. The SSH tunnel encrypts
traffic; the dashboard is not exposed directly to the public internet.

## Updating

Upload a new deployment archive, extract it over the application source
(preserving `.env` and `data/`), then run:

```bash
cd /opt/crypto-early-warning
sudo docker compose up -d --build
```

The SQLite database persists in `data/` across container rebuilds. Back it up
before major updates.
