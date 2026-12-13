#!/usr/bin/env python3
"""Build a self-contained private offline ZIP from the existing public runtime bundle."""
from pathlib import Path
import base64, hashlib, re, zipfile

root = Path(__file__).resolve().parents[2]
private = root / "private-chat"
runtime = root / "offline" / "gritos-offline-linux-amd64.zip"
output = private / "offline" / "private-offline-linux-amd64.zip"
online = (private / "install.sh").read_text()
m = re.search(r"<<'PAYLOAD' \| tar -xz -C \"\$tmp\"\n(.*?)\nPAYLOAD", online, re.S)
if not m:
    raise RuntimeError("Missing application payload in online installer")
app = base64.b64decode(m.group(1))
with zipfile.ZipFile(runtime) as z:
    sums = dict((name, digest) for digest, name in (line.split("  ", 1) for line in z.read("SHA256SUMS").decode().splitlines() if line.strip()))
    data = {}
    for name in ("python.tar.gz", "extras.tar.gz"):
        data[name] = z.read(name)
        if hashlib.sha256(data[name]).hexdigest() != sums[name]:
            raise RuntimeError("Runtime checksum mismatch: " + name)
data["app.tar.gz"] = app
data["launcher.py"] = (private / "offline" / "launcher.py").read_bytes()
data["install.sh"] = (private / "offline" / "install.sh").read_bytes()
data["MODE"] = b"private\n"
data["SHA256SUMS"] = "".join(hashlib.sha256(v).hexdigest() + "  " + k + "\n" for k,v in data.items()).encode()
data["README.txt"] = b"Private chat for Linux x86_64/systemd. Extract all files and run sudo bash install.sh LOCAL_IP. Both the room code and a different admin password are requested. HTTPS uses a local CA; import /opt/private-chat-local/ca.crt on trusted devices. Users are informed that the administrator retains messages and media after normal-user expiry. Data: /opt/private-chat-local/data. No internet required for installation.\n"
with zipfile.ZipFile(output, "w", compression=zipfile.ZIP_STORED) as z:
    for name, value in data.items():
        z.writestr(zipfile.ZipInfo(name, (2026, 1, 1, 0, 0, 0)), value)
with zipfile.ZipFile(output) as z:
    assert z.testzip() is None
    for line in z.read("SHA256SUMS").decode().splitlines():
        digest, name = line.split("  ", 1)
        assert hashlib.sha256(z.read(name)).hexdigest() == digest
print(output)
