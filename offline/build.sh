#!/usr/bin/env bash
# Build the original Gritos offline ZIP on an internet-connected Linux x86_64 builder.
# The resulting ZIP itself installs without a network connection.
set -Eeuo pipefail
cd "$(dirname "$0")/.."
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
export VITE_TRYSTERO_APP_ID=GRITOS_OFFLINE_NAMESPACE_7db6378e
npm ci --no-audit --no-fund
npm run build
curl -fsSL --retry 3 'https://github.com/astral-sh/python-build-standalone/releases/download/20261211/cpython-3.13.18%2B20261211-x86_64-unknown-linux-gnu-install_only_stripped.tar.gz' -o "$work/python.tar.gz"
echo '611aa9224aa2888f72cb561e68938a16fd6fdfef92a2bbdaee439adf54b61dca  python.tar.gz' | (cd "$work" && sha256sum -c -)
mkdir -p "$work/runtime" "$work/extras"
tar -xzf "$work/python.tar.gz" -C "$work/runtime"
"$work/runtime/python/bin/python3" -m pip install --only-binary=:all: --disable-pip-version-check --target "$work/extras" cryptography==51.0.1 cffi==2.1.1 pycparser==3.12
tar -czf "$work/extras.tar.gz" -C "$work/extras" .
tar -czf "$work/app.tar.gz" -C dist .
cp offline/launcher.py offline/install.sh "$work/"
printf 'original\n' > "$work/MODE"
printf 'Ubuntu Linux x86_64 with systemd. Extract all files, then sudo bash install.sh LOCAL_IP. Trust the generated local CA on client devices. Installation is offline; P2P signaling requires a configured reachable relay.\n' > "$work/README.txt"
(cd "$work"; sha256sum python.tar.gz extras.tar.gz app.tar.gz launcher.py install.sh MODE > SHA256SUMS)
python3 - "$work" <<'PY'
from pathlib import Path
import sys, zipfile
p=Path(sys.argv[1])
names=('python.tar.gz','extras.tar.gz','app.tar.gz','launcher.py','install.sh','MODE','SHA256SUMS','README.txt')
with zipfile.ZipFile('offline/gritos-offline-linux-amd64.zip','w',zipfile.ZIP_DEFLATED,compresslevel=3) as z:
    for n in names: z.write(p/n,n)
with zipfile.ZipFile('offline/gritos-offline-linux-amd64.zip') as z: assert z.testzip() is None
PY
