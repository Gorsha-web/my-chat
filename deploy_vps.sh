#!/usr/bin/env bash
set -e

apt-get update && apt-get install -y git curl ca-certificates
if ! command -v docker >/dev/null 2>&1; then
    curl -fsSL https://get.docker.com | sh
fi

mkdir -p /opt
if [ ! -d /opt/my-chat ]; then
    git clone https://github.com/Gorsha-web/my-chat.git /opt/my-chat
fi
cd /opt/my-chat

if [ ! -f .env ]; then
    cp .env.example .env
    SEC=$(openssl rand -hex 32)
    DBP=$(openssl rand -hex 16)
    sed -i "s|SECRET_KEY=.*|SECRET_KEY=$SEC|" .env
    sed -i "s|POSTGRES_PASSWORD=.*|POSTGRES_PASSWORD=$DBP|" .env
fi

docker compose up -d --build
echo "VPS_DEPLOY_OK"
