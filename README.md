# My-Chat Corporate Messenger

Stack: FastAPI, PostgreSQL 16, SQLAlchemy, JWT, WebSocket, Tailwind CSS, Nginx, Docker Compose.

## Local Run
cp .env.example .env
docker compose up -d --build

## VPS Deployment
bash deploy_vps.sh

## CI/CD Secrets (GitHub Actions)
Add repository secrets in Settings -> Secrets and variables -> Actions:
- VPS_HOST
- VPS_USER
- VPS_SSH_KEY
- VPS_PORT
- DEPLOY_ENABLED = true
