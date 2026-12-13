#!/usr/bin/env bash
set -Eeuo pipefail
trap 'echo "Installation failed at line $LINENO" >&2' ERR
if [[ $(id -u) != 0 ]]; then echo 'Run as root or use sudo.' >&2; exit 1; fi
host=${1:-}
if [[ -z "$host" || ! "$host" =~ ^[a-zA-Z0-9][a-zA-Z0-9.-]*[a-zA-Z0-9]$ || "$host" != *.* ]]; then echo 'Usage: install.sh DOMAIN_OR_PUBLIC_IPV4' >&2; exit 1; fi
base=/opt/gritos-fa
site=/etc/nginx/sites-available/gritos-fa
root=/var/www/gritos-fa
if [[ -f "$base/host" && $(cat "$base/host") != "$host" ]]; then echo 'This installation already uses another hostname.' >&2; exit 1; fi
if [[ ! -f "$site" ]]; then
  listeners=$(ss -H -ltnp '( sport = :80 or sport = :443 )')
  if [[ -n "$listeners" ]]; then
    # A previous attempt can have installed nginx before reaching site creation.
    if [[ ! -f "$base/host" || $(cat "$base/host") != "$host" ]] ||
       [[ -n $(ss -H -ltn 'sport = :443') ]] ||
       grep -qv '"nginx"' <<< "$listeners" ||
       [[ -n $(find /etc/nginx/sites-enabled -mindepth 1 -maxdepth 1 ! -name default -print -quit 2>/dev/null) ]] ||
       [[ -n $(find /etc/nginx/conf.d -maxdepth 1 -name '*.conf' -print -quit 2>/dev/null) ]]; then
      echo 'Ports 80/443 already in use; refusing to alter existing services.' >&2; exit 1
    fi
    echo 'Resuming previous Gritos installation.'
  fi
fi
export DEBIAN_FRONTEND=noninteractive
apt-get update -qq
apt-get install -y -qq git curl ca-certificates nginx python3-venv xz-utils libatomic1
mkdir -p "$base" "$root" /var/www/gritos-acme
printf '%s\n' "$host" > "$base/host"
case $(uname -m) in x86_64) arch=x64;; aarch64) arch=arm64;; *) echo 'Unsupported CPU architecture' >&2; exit 1;; esac
if [[ ! -x "$base/node/bin/node" ]]; then
  tmp=$(mktemp -d)
  curl -fsSL https://nodejs.org/dist/latest-v26.x/SHASUMS256.txt -o "$tmp/SHASUMS256.txt"
  archive=$(awk -v a="$arch" '$2 ~ ("^node-v26[.].*-linux-" a "[.]tar[.]xz$") {print $2; exit}' "$tmp/SHASUMS256.txt")
  [[ -n "$archive" ]]
  curl -fsSL "https://nodejs.org/dist/latest-v26.x/$archive" -o "$tmp/$archive"
  (cd "$tmp" && grep -F "  $archive" SHASUMS256.txt | sha256sum -c -)
  mkdir -p "$base/node"
  tar -xJf "$tmp/$archive" --strip-components=1 -C "$base/node"
  rm -rf "$tmp"
fi
export PATH="$base/node/bin:$PATH"
node --version
npm --version
if [[ ! -d "$base/source/.git" ]]; then
  git clone --branch main --single-branch https://github.com/smorad3363/gritos.git "$base/source"
else
  git -C "$base/source" pull --ff-only origin main
fi
cd "$base/source"
if [[ ! -f .env ]]; then printf 'VITE_TRYSTERO_APP_ID=%s/gritos\n' "$(cat /proc/sys/kernel/random/uuid)" > .env; fi
npm ci --no-audit --no-fund
npm run build
mkdir -p "$root/assets"
cp -a dist/assets/. "$root/assets/"
cp -a dist/. "$root/"
if [[ ! -f "$site" ]]; then
cat > "$site" <<EOF
server {
  listen 80;
  server_name $host;
  root $root;
  location ^~ /.well-known/acme-challenge/ { root /var/www/gritos-acme; try_files \$uri =404; }
  location / { return 503; }
}
EOF
ln -sfn "$site" /etc/nginx/sites-enabled/gritos-fa
nginx -t
systemctl enable --now nginx
systemctl reload nginx
fi
if [[ ! -x "$base/certbot/bin/certbot" ]]; then
  python3 -m venv "$base/certbot"
  "$base/certbot/bin/pip" install -q 'certbot>=5.4,<6'
fi
args=(-d "$host")
if [[ "$host" =~ ^[0-9]+\.[0-9]+\.[0-9]+\.[0-9]+$ ]]; then
  args=(--ip-address "$host" --preferred-profile shortlived)
fi
"$base/certbot/bin/certbot" certonly --webroot -w /var/www/gritos-acme --cert-name "gritos-fa-$host" --keep-until-expiring --agree-tos --register-unsafely-without-email -n "${args[@]}"
cat > "$site" <<EOF
server {
  listen 80;
  server_name $host;
  location ^~ /.well-known/acme-challenge/ { root /var/www/gritos-acme; try_files \$uri =404; }
  location / { return 301 https://$host\$request_uri; }
}
server {
  listen 443 ssl;
  server_name $host;
  ssl_certificate /etc/letsencrypt/live/gritos-fa-$host/fullchain.pem;
  ssl_certificate_key /etc/letsencrypt/live/gritos-fa-$host/privkey.pem;
  ssl_protocols TLSv1.2 TLSv1.3;
  root $root;
  index index.html;
  access_log off;
  add_header X-Frame-Options DENY always;
  add_header X-Content-Type-Options nosniff always;
  add_header Referrer-Policy no-referrer always;
  location / { try_files \$uri \$uri/ =404; }
}
EOF
nginx -t && systemctl reload nginx
cat > /etc/systemd/system/gritos-fa-renew.service <<EOF
[Unit]
Description=Renew Gritos HTTPS certificate
[Service]
Type=oneshot
ExecStart=$base/certbot/bin/certbot -q renew --cert-name gritos-fa-$host --deploy-hook "/usr/bin/systemctl reload nginx"
EOF
cat > /etc/systemd/system/gritos-fa-renew.timer <<'EOF'
[Unit]
Description=Check Gritos certificate twice daily
[Timer]
OnCalendar=*-*-* 00,12:00:00
Persistent=true
[Install]
WantedBy=timers.target
EOF
systemctl daemon-reload
systemctl enable --now gritos-fa-renew.timer
curl -fsS --resolve "$host:443:127.0.0.1" "https://$host/" -o /dev/null
printf '\nReady: https://%s/\n' "$host"
