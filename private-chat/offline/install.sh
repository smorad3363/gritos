#!/usr/bin/env bash
set -Eeuo pipefail
cd "$(dirname "$0")"
[[ $(uname -m) == x86_64 ]] || { echo "Linux x86_64 required"; exit 1; }
[[ $(id -u) == 0 ]] || { echo "Run using sudo bash install.sh"; exit 1; }
mode=$(cat MODE)
case "$mode" in original) name=gritos-local; default_port=8443;; private) name=private-chat-local; default_port=8444;; *) exit 1;; esac
host=""
if [[ $# -ge 1 ]]; then host=$1; else read -r -p "Local server IPv4 or hostname: " host </dev/tty; fi
[[ "$host" =~ ^[A-Za-z0-9][A-Za-z0-9.-]*$ ]] || { echo "Invalid host"; exit 1; }
port=$default_port
if [[ $# -ge 2 ]]; then port=$2; fi
[[ "$port" =~ ^[0-9]{2,5}$ ]] && (( 10#$port >= 1024 && 10#$port <= 65535 )) || { echo "Invalid port (1024-65535)"; exit 1; }
base=/opt/$name
if [[ -f "$base/endpoint" ]]; then
 [[ $(cat "$base/endpoint") == "$host:$port" ]] || { echo "Existing installation uses another endpoint"; exit 1; }
elif [[ -e "$base" ]] || [[ -n $(ss -H -ltn "sport = :$port") ]]; then
 echo "Target directory or port already in use"; exit 1
fi
sha256sum -c SHA256SUMS
if [[ "$mode" == private && ! -s "$base/data/room.key" ]]; then
 read -r -s -p "Room code: " code </dev/tty; echo
 [[ "$code" =~ ^[0-9]{3,32}$ ]] || { echo "Invalid numeric code"; exit 1; }
fi
if [[ "$mode" == private && ! -s "$base/data/admin.key" ]]; then
 read -r -s -p "Admin password: " admin_code </dev/tty; echo
 [[ ${#admin_code} -ge 8 && ${#admin_code} -le 128 ]] || { echo "Use an admin password of 8 to 128 characters."; exit 1; }
 room_code=${code-}
 if [[ -s "$base/data/room.key" ]]; then room_code=$(cat "$base/data/room.key"); fi
 [[ "$admin_code" != "$room_code" ]] || { echo "Admin password must differ from room code."; exit 1; }
 unset room_code
fi
if ! id "$name" >/dev/null 2>&1; then useradd --system --no-create-home --shell /usr/sbin/nologin "$name"; fi
install -d -m 755 "$base"
printf '%s\n' "$host:$port" > "$base/endpoint"
install -d -m 755 "$base/runtime" "$base/extras" "$base/app"
tar -xzf python.tar.gz -C "$base/runtime"
tar -xzf extras.tar.gz -C "$base/extras"
tar -xzf app.tar.gz -C "$base/app"
install -m 644 launcher.py "$base/launcher.py"
if [[ "$mode" == private ]]; then
 install -d -o "$name" -g "$name" -m 700 "$base/data"
 if [[ ! -s "$base/data/room.key" ]]; then
  (umask 077; printf '%s\n' "$code" > "$base/data/room.key")
  chown "$name:$name" "$base/data/room.key"
 fi
 if [[ ! -s "$base/data/admin.key" ]]; then
  (umask 077; printf '%s\n' "$admin_code" > "$base/data/admin.key")
  chown "$name:$name" "$base/data/admin.key"
  unset admin_code
 fi
 unset code
fi
PYTHONPATH="$base/extras" "$base/runtime/python/bin/python3" "$base/launcher.py" prepare "$host" "$mode"
chgrp "$name" "$base/tls" "$base/tls/server.key"
chmod 750 "$base/tls"
chmod 640 "$base/tls/server.key"
chmod 644 "$base/tls/server.crt" "$base/ca.crt"
cat > "/etc/systemd/system/$name.service" <<EOF
[Unit]
Description=Local web service ($name)
After=network.target
[Service]
Type=simple
User=$name
Group=$name
WorkingDirectory=$base
Environment=PYTHONUNBUFFERED=1
Environment=PYTHONDONTWRITEBYTECODE=1
ExecStart=$base/runtime/python/bin/python3 $base/launcher.py $mode $host $port
Restart=on-failure
RestartSec=2
UMask=0077
NoNewPrivileges=true
PrivateTmp=true
ProtectSystem=strict
ProtectHome=true
ReadWritePaths=-$base/data
[Install]
WantedBy=multi-user.target
EOF
systemctl daemon-reload
systemctl enable "$name"
systemctl restart "$name"
sleep 2
systemctl is-active "$name"
"$base/runtime/python/bin/python3" - "$host" "$port" "$base/ca.crt" <<'PY'
import ssl,socket,sys
h,p,ca=sys.argv[1:]; ctx=ssl.create_default_context(cafile=ca)
with socket.create_connection(('127.0.0.1',int(p)),timeout=5) as raw:
 with ctx.wrap_socket(raw,server_hostname=h) as c:
  c.sendall(('GET / HTTP/1.0\r\nHost: '+h+'\r\n\r\n').encode())
  assert b'200' in c.recv(4096).split(b'\r\n')[0]
print('HTTPS check OK')
PY
printf '\nReady: https://%s:%s/\nCA certificate: %s/ca.crt\nImport the CA certificate on trusted client devices for HTTPS.\n' "$host" "$port" "$base"
