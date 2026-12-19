#!/usr/bin/env bash
# Mengembalikan VPS lab ke kondisi bersih. Jalankan di antara gladi dan sebelum tampil.
# HANYA untuk VPS lab: skrip ini menghapus log sistem.
set -uo pipefail

if [[ $EUID -ne 0 ]]; then
  echo "Jalankan sebagai root: sudo /opt/demo/reset.sh" >&2
  exit 1
fi

echo "==> Menghentikan layanan demo"
systemctl stop leaky-api demo-backend report-worker 2>/dev/null
systemctl reset-failed 2>/dev/null

echo "==> Membersihkan site demo.local (Demo 3)"
rm -f /etc/nginx/sites-enabled/demo.local /etc/nginx/sites-available/demo.local*
nginx -t && systemctl reload nginx

echo "==> Membersihkan Redis (Demo 5)"
for dir in /srv/ops-mcp/redis /opt/redis; do
  if [[ -f "$dir/compose.yaml" || -f "$dir/docker-compose.yml" ]]; then
    (cd "$dir" && docker compose down)
  fi
  rm -rf "$dir"
done

echo "==> Mengosongkan audit log dan log sistem"
: > /var/log/ops-mcp-audit.log
journalctl --rotate >/dev/null 2>&1
journalctl --vacuum-time=1s >/dev/null 2>&1
dmesg -C

echo "Lab bersih."
