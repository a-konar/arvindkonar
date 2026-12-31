#!/usr/bin/env bash
# Deploy the shop, and write down that we did.
set -euo pipefail
cd /srv/shop
docker compose up -d --build shop
echo "$(date -u +%FT%TZ) commit=$(git rev-parse --short HEAD) by=$USER message=\"$(git log -1 --pretty=%s)\"" \
  | tee -a /var/log/shop-deploys.log
