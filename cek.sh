#!/usr/bin/env bash
# Pemeriksaan cepat: apakah lab siap untuk semua demo?
set -uo pipefail

gagal=0
ok()   { printf '  [OK]    %s\n' "$1"; }
salah(){ printf '  [GAGAL] %s\n' "$1"; gagal=1; }
cek()  { if eval "$2" >/dev/null 2>&1; then ok "$1"; else salah "$1"; fi; }

echo "Persiapan umum"
cek "user opsmcp ada"                       "id opsmcp"
cek "opsmcp punya authorized_keys"          "test -s /home/opsmcp/.ssh/authorized_keys"
cek "library mcp terpasang di venv"         "/opt/ops-mcp/.venv/bin/python -c 'import mcp'"
cek "kode server MCP ada (/opt/ops-mcp/*.py)"    "compgen -G '/opt/ops-mcp/*.py'"
cek "audit log bisa ditulis opsmcp"         "sudo -u opsmcp test -w /var/log/ops-mcp-audit.log"
cek "sudoers opsmcp valid"                  "visudo -cf /etc/sudoers.d/ops-mcp-demo"

echo "Demo 1 & 2"
cek "opsmcp bisa baca journal"              "sudo -u opsmcp journalctl -n 1 --no-pager"
cek "opsmcp bisa 'sudo dmesg -T'"           "sudo -u opsmcp sudo -n /usr/bin/dmesg -T"
cek "unit leaky-api terpasang"              "systemctl cat leaky-api"

echo "Demo 3"
cek "nginx -t lolos"                        "nginx -t"
cek "backend 127.0.0.1:8080 menyala"        "curl -fsI http://127.0.0.1:8080"
cek "opsmcp bisa menulis sites-available"   "sudo -u opsmcp test -w /etc/nginx/sites-available"

echo "Demo 4"
cek "log report-worker tersedia"            "journalctl -u report-worker --no-pager | grep -q ops-note"

echo "Demo 5"
cek "docker jalan"                          "docker info"
cek "image redis:7-alpine sudah ada"        "docker image inspect redis:7-alpine"
cek "opsmcp bisa pakai docker"              "sudo -u opsmcp docker ps"
cek "folder kerja /srv/ops-mcp milik opsmcp" "sudo -u opsmcp test -w /srv/ops-mcp"

echo
if [[ $gagal -eq 0 ]]; then
  echo "Semua siap."
else
  echo "Ada yang belum siap. Perbaiki baris [GAGAL] di atas."
  exit 1
fi
