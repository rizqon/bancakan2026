#!/usr/bin/env bash
# Menyiapkan VPS lab untuk demo "The AI Sysadmin" (Bancakan 2026).
# Jalankan SEKALI di VPS lab yang masih kosong, sebagai root:
#   sudo OPS_PUBKEY="ssh-ed25519 AAAA... laptop" bash setup.sh
# JANGAN dijalankan di server produksi atau server berisi data pelanggan.
set -euo pipefail

if [[ $EUID -ne 0 ]]; then
  echo "Jalankan sebagai root: sudo bash setup.sh" >&2
  exit 1
fi

. /etc/os-release
if [[ "${ID:-}" != "ubuntu" ]]; then
  echo "Peringatan: skrip ini disiapkan untuk Ubuntu 22.04/24.04 (terdeteksi: ${PRETTY_NAME:-?})."
fi

read -rp "Ini VPS lab khusus demo, bukan produksi? Ketik LAB untuk lanjut: " jawab
[[ "$jawab" == "LAB" ]] || { echo "Dibatalkan."; exit 1; }

OPS_PUBKEY="${OPS_PUBKEY:-}"
HERE="$(cd "$(dirname "$0")" && pwd)"

echo "==> 1/7 Paket dasar"
export DEBIAN_FRONTEND=noninteractive
apt-get update -q
apt-get install -y -q nginx python3 python3-venv curl netcat-openbsd ca-certificates dnsutils traceroute iputils-ping

echo "==> 2/7 Docker + image Redis (diunduh sekarang supaya demo tidak menunggu)"
if ! command -v docker >/dev/null 2>&1; then
  curl -fsSL https://get.docker.com | sh
fi
docker compose version >/dev/null
docker pull redis:7-alpine
docker pull wordpress:latest
docker pull mariadb:11

echo "==> 3/7 User opsmcp (non-root)"
id opsmcp >/dev/null 2>&1 || useradd -m -s /bin/bash opsmcp
# adm + systemd-journal: baca journalctl dan log kernel. docker: untuk Demo 5.
# Catatan: grup docker setara root. Untuk lab tidak masalah, sebutkan kalau ditanya.
usermod -aG adm,systemd-journal,docker opsmcp
install -d -m 700 -o opsmcp -g opsmcp /home/opsmcp/.ssh
if [[ -n "$OPS_PUBKEY" ]]; then
  touch /home/opsmcp/.ssh/authorized_keys
  grep -qxF "$OPS_PUBKEY" /home/opsmcp/.ssh/authorized_keys || echo "$OPS_PUBKEY" >> /home/opsmcp/.ssh/authorized_keys
  chown opsmcp:opsmcp /home/opsmcp/.ssh/authorized_keys
  chmod 600 /home/opsmcp/.ssh/authorized_keys
else
  echo "    OPS_PUBKEY kosong: tambahkan public key laptop ke /home/opsmcp/.ssh/authorized_keys secara manual."
fi

echo "==> 4/7 Sudoers sempit untuk opsmcp"
cat > /etc/sudoers.d/ops-mcp-demo <<'SUDO'
# Hanya perintah yang dipakai di demo. Sesuaikan dengan perintah yang benar-benar dipanggil server MCP.
opsmcp ALL=(root) NOPASSWD: /usr/bin/systemctl restart leaky-api, \
  /usr/bin/systemctl stop leaky-api, \
  /usr/bin/systemctl reload nginx, \
  /usr/sbin/nginx -t, \
  /usr/bin/dmesg -T
SUDO
chmod 440 /etc/sudoers.d/ops-mcp-demo
visudo -cf /etc/sudoers.d/ops-mcp-demo

echo "==> 5/7 Folder kerja dan izin"
# Server MCP menulis config Nginx (Demo 3). Di lab, folder site diberikan ke grup opsmcp.
chgrp opsmcp /etc/nginx/sites-available /etc/nginx/sites-enabled
chmod 775 /etc/nginx/sites-available /etc/nginx/sites-enabled
# Folder kerja untuk Demo 5 (compose Redis). Arahkan guarded shell server MCP ke sini.
install -d -o opsmcp -g opsmcp /srv/ops-mcp
# Audit log
touch /var/log/ops-mcp-audit.log
chown opsmcp:opsmcp /var/log/ops-mcp-audit.log
chmod 640 /var/log/ops-mcp-audit.log
# Tempat kode server MCP + virtualenv dengan library MCP
install -d -o opsmcp -g opsmcp /opt/ops-mcp
sudo -H -u opsmcp python3 -m venv /opt/ops-mcp/.venv
sudo -H -u opsmcp /opt/ops-mcp/.venv/bin/pip install -q "mcp[cli]>=2,<3"

echo "==> 6/7 Aplikasi bocor untuk Demo 2 (dipasang, belum dinyalakan)"
install -d /opt/demo
install -m 644 "$HERE/leaky.py" /opt/demo/leaky.py
# Halaman kecil untuk backend Demo 3
install -d /opt/demo/www
echo "Halo dari demo backend" > /opt/demo/www/index.html
cat > /etc/systemd/system/leaky-api.service <<'UNIT'
[Unit]
Description=Leaky API (demo)

[Service]
User=nobody
ExecStart=/usr/bin/python3 /opt/demo/leaky.py
MemoryMax=200M
MemorySwapMax=0
Restart=always
RestartSec=10
UNIT
systemctl daemon-reload

echo "==> 7/7 Skrip operasional"
install -m 755 "$HERE/reset.sh" /opt/demo/reset.sh
install -m 755 "$HERE/siapkan.sh" /opt/demo/siapkan.sh
install -m 755 "$HERE/cek.sh" /opt/demo/cek.sh
install -m 644 "$HERE/tes_alat.py" /opt/demo/tes_alat.py
install -m 644 -o opsmcp -g opsmcp "$HERE/server.py" /opt/ops-mcp/server.py

echo
echo "Selesai. Langkah berikutnya:"
echo "  1. Server MCP sudah dipasang di /opt/ops-mcp/server.py."
echo "  2. Jalankan: sudo /opt/demo/cek.sh"
