# Lab demo: The AI Sysadmin (Bancakan 2026)

Skrip untuk menyiapkan satu VPS lab khusus demo. Diuji sintaksnya, belum dijalankan di VPS sungguhan, jadi lakukan gladi dulu.

Kebutuhan: VPS baru Ubuntu 22.04/24.04, 2 vCPU, 2 GB RAM. Jangan pakai server produksi atau server yang berisi data pelanggan.

## 1. Pasang (sekali)

Dari laptop:

```bash
scp -r demo-lab root@IP-VPS:/root/
ssh root@IP-VPS
cd /root/demo-lab
sudo OPS_PUBKEY="$(cat ~/.ssh/id_ed25519.pub)" bash setup.sh   # isi dengan public key LAPTOP
```

`setup.sh` juga memasang `server.py` (server MCP) ke `/opt/ops-mcp/server.py`. Uji tanpa AI:

```bash
sudo -u opsmcp /opt/ops-mcp/.venv/bin/python /opt/demo/tes_alat.py
```

## 2. Sambungkan dari laptop

`.mcp.json` di folder project Claude Code:

```json
{"mcpServers": {"ops": {
  "command": "ssh",
  "args": ["-T", "opsmcp@IP-VPS", "/opt/ops-mcp/.venv/bin/python /opt/ops-mcp/server.py"]
}}}
```

Tes koneksi: `ssh -T opsmcp@IP-VPS echo ok`

## 3. Sesuaikan server MCP

Beberapa hal di lab ini mengikuti asumsi; cocokkan dengan kode server MCP:

- Perintah yang butuh root dipanggil lewat `sudo`: `systemctl restart/stop leaky-api`, `systemctl reload nginx`, `nginx -t`, `dmesg -T`. Daftar lengkapnya ada di `/etc/sudoers.d/ops-mcp-demo`.
- Folder kerja guarded shell untuk Demo 5 adalah `/srv/ops-mcp` (misalnya `/srv/ops-mcp/redis`).
- Audit log ditulis ke `/var/log/ops-mcp-audit.log`.
- Config Nginx ditulis ke `/etc/nginx/sites-available` dan di-symlink ke `sites-enabled`.
