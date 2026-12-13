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