#!/usr/bin/env bash
# Install or update OpenAnalyst on an Ubuntu server. Run as root; running it again updates.
#   sudo bash setup.sh [address]
# The address is a domain that points here. Without one, a free sslip.io name is used, which
# contains the server's IP address, so that HTTPS works.
set -euo pipefail
repository=https://github.com/Slok9931/OpenAnalyst.git
folder=/opt/openanalyst
[ "$(id -u)" = 0 ] || { echo "Run this with sudo"; exit 1; }

export DEBIAN_FRONTEND=noninteractive
apt-get update -q
apt-get install -qy docker.io docker-compose-v2 docker-buildx git openssl curl python3 cron
systemctl enable --now docker

# Oracle's Ubuntu images refuse everything except SSH, on top of the rules in the console.
rules=/etc/iptables/rules.v4
for port in "tcp 443" "udp 443" "tcp 80"; do
  read -r protocol number <<< "$port"
  rule="INPUT -p $protocol --dport $number -j ACCEPT"
  # shellcheck disable=SC2086
  iptables -C $rule 2>/dev/null || iptables -I $rule
  if [ -f "$rules" ] && ! grep -qF -- "-A $rule" "$rules"; then
    sed -i "0,/^-A INPUT -j REJECT/s//-A $rule\n&/" "$rules"
  fi
done

if [ -d "$folder/.git" ]; then
  if [ -n "$(cd "$folder" && docker compose ps -q db 2> /dev/null)" ]; then
    "$folder/deploy/backup.sh"
  fi
  # deploy/update.sh leaves the server on a released version. This follows the main branch instead.
  git -C "$folder" fetch -q --depth 1 origin main
  git -C "$folder" checkout -q -B main FETCH_HEAD
  if [ -f "$folder/.env" ]; then sed -i '/^VERSION=/d; /^IMAGES=/d' "$folder/.env"; fi
else
  git clone --depth 1 "$repository" "$folder"
fi
cd "$folder"

address=${1:-}
if [ -z "$address" ]; then
  ip=$(curl -4fsS --retry 5 https://checkip.amazonaws.com)
  address="${ip//./-}.sslip.io"
fi
./deploy/init-env.sh "$address"

docker compose up -d --build --wait --wait-timeout 300
docker image prune -f > /dev/null

echo "15 3 * * * root $folder/deploy/backup.sh > /var/log/openanalyst-backup.log 2>&1" > /etc/cron.d/openanalyst-backup
echo "OpenAnalyst runs at https://$(sed -n 's/^SITE_ADDRESS=//p' .env)"
