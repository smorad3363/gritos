#!/usr/bin/env bash
set -Eeuo pipefail
trap 'echo "Installation failed at line $LINENO" >&2' ERR
[[ $(id -u) == 0 ]] || { echo "Run as root"; exit 1; }
host=""
if [[ $# -gt 0 ]]; then host="$1"; else read -r -p "Domain: " host </dev/tty; fi
[[ "$host" =~ ^[a-zA-Z0-9][a-zA-Z0-9.-]*[a-zA-Z0-9]$ && "$host" == *.* && ! "$host" =~ ^[0-9.]+$ ]] || { echo "Enter a valid domain"; exit 1; }
base=/opt/simple-chat
data=/var/lib/simple-chat
site=/etc/nginx/sites-available/simple-chat
if [[ -f "$data/host" ]]; then
 [[ $(cat "$data/host") == "$host" ]] || { echo "Existing installation uses another domain"; exit 1; }
elif [[ -e "$data/chat.sqlite3" || -e "$base/server.py" || -e "$site" ]] || [[ -n $(ss -H -ltn '( sport = :80 or sport = :443 or sport = :18765 )') ]]; then
 echo "Existing service detected; use a clean server to avoid overwriting it."; exit 1
fi
if [[ ! -s "$data/room.key" ]]; then
 read -r -s -p "Room code: " code </dev/tty; echo
 [[ "$code" =~ ^[0-9]{3,32}$ ]] || { echo "Use a numeric code, at least three digits."; exit 1; }
fi
if [[ ! -s "$data/admin.key" ]]; then
 read -r -s -p "Admin password: " admin_code </dev/tty; echo
 [[ ${#admin_code} -ge 8 && ${#admin_code} -le 128 ]] || { echo "Use an admin password of 8 to 128 characters."; exit 1; }
 room_code=${code-}
 if [[ -s "$data/room.key" ]]; then room_code=$(cat "$data/room.key"); fi
 [[ "$admin_code" != "$room_code" ]] || { echo "Admin password must differ from room code."; exit 1; }
 unset room_code
fi
export DEBIAN_FRONTEND=noninteractive
export NEEDRESTART_MODE=l
apt-get update -qq
apt-get install -y -qq python3 nginx certbot ca-certificates curl
if ! id simplechat >/dev/null 2>&1; then useradd --system --no-create-home --shell /usr/sbin/nologin simplechat; fi
install -d -m 755 "$base"
install -d -o simplechat -g simplechat -m 700 "$data" "$data/media"
printf '%s\n' "$host" > "$data/host"
chmod 600 "$data/host"
if [[ ! -s "$data/room.key" ]]; then
 printf '%s\n' "$code" > "$data/room.key"
 chmod 600 "$data/room.key"
 chown simplechat:simplechat "$data/room.key"
 unset code
fi
if [[ ! -s "$data/admin.key" ]]; then
 (umask 077; printf '%s\n' "$admin_code" > "$data/admin.key")
 chown simplechat:simplechat "$data/admin.key"
 unset admin_code
fi
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
base64 -d <<'PAYLOAD' | tar -xz -C "$tmp"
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
87n53HxuPjefm8/N5+Zz8/lTf/4fOQN+pQDIAAA=
PAYLOAD
for f in server.py app.js style.css index.html sw.js; do install -m 644 "$tmp/$f" "$base/$f"; done
python3 -m py_compile "$base/server.py"
cat > /etc/systemd/system/simple-chat.service <<EOF
[Unit]
Description=Private single-room service
After=network.target
[Service]
Type=simple
User=simplechat
Group=simplechat
WorkingDirectory=$base
Environment=PYTHONUNBUFFERED=1
Environment=CHAT_HOST=$host
ExecStart=/usr/bin/python3 $base/server.py
Restart=on-failure
RestartSec=2
UMask=0077
NoNewPrivileges=true
PrivateTmp=true
ProtectSystem=strict
ProtectHome=true
ReadWritePaths=$data
[Install]
WantedBy=multi-user.target
EOF
systemctl daemon-reload
systemctl enable simple-chat
systemctl restart simple-chat
install -d -m 755 /var/www/simple-chat-acme
if [[ ! -f "$site" ]]; then
cat > "$site" <<EOF
server {
 listen 80;
 server_name $host;
 location ^~ /.well-known/acme-challenge/ { root /var/www/simple-chat-acme; try_files \$uri =404; }
 location / { return 503; }
}
EOF
ln -sfn "$site" /etc/nginx/sites-enabled/simple-chat
nginx -t
systemctl enable --now nginx
systemctl reload nginx
fi
certbot certonly --webroot -w /var/www/simple-chat-acme --cert-name "simple-chat-$host" --keep-until-expiring --agree-tos --register-unsafely-without-email -n -d "$host"
cat > "$site" <<EOF
server {
 listen 80;
 server_name $host;
 location ^~ /.well-known/acme-challenge/ { root /var/www/simple-chat-acme; try_files \$uri =404; }
 location / { return 301 https://$host\$request_uri; }
}
server {
 listen 443 ssl;
 server_name $host;
 ssl_certificate /etc/letsencrypt/live/simple-chat-$host/fullchain.pem;
 ssl_certificate_key /etc/letsencrypt/live/simple-chat-$host/privkey.pem;
 ssl_protocols TLSv1.2 TLSv1.3;
 access_log off;
 client_max_body_size 50m;
 location / {
  proxy_pass http://127.0.0.1:18765;
  proxy_set_header Host \$host;
  proxy_set_header X-Real-IP \$remote_addr;
  proxy_set_header X-Forwarded-Proto https;
  proxy_request_buffering off;
  proxy_buffering off;
  proxy_read_timeout 120s;
  proxy_send_timeout 120s;
 }
}
EOF
nginx -t
systemctl reload nginx
install -d -m 755 /etc/letsencrypt/renewal-hooks/deploy
printf '#!/bin/sh\nsystemctl reload nginx\n' > /etc/letsencrypt/renewal-hooks/deploy/simple-chat
chmod 755 /etc/letsencrypt/renewal-hooks/deploy/simple-chat
systemctl enable --now certbot.timer
curl -fsS --resolve "$host:443:127.0.0.1" "https://$host/" -o /dev/null
printf '\nReady: https://%s/\n' "$host"
