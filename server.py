"""Server MCP untuk mengelola VPS lab lewat AI (demo The AI Sysadmin, Bancakan 2026).

Dijalankan oleh klien MCP (misalnya Claude Code) lewat SSH sebagai user `opsmcp`.
Butuh library mcp versi 2 (pip install "mcp[cli]>=2,<3").
Transport: stdio. JANGAN pakai print(): stdout adalah kanal JSON-RPC.
"""
from __future__ import annotations

import asyncio
import logging
import os
import re
import shlex
import sys
from datetime import datetime
from pathlib import Path
from typing import Literal

from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError

# ---------------------------------------------------------------- konfigurasi
WORKDIR = Path(os.environ.get("OPS_MCP_WORKDIR", "/srv/ops-mcp")).resolve()
AUDIT_LOG = Path(os.environ.get("OPS_MCP_AUDIT", "/var/log/ops-mcp-audit.log"))
NGINX_AVAILABLE = Path(os.environ.get("OPS_MCP_NGINX_AVAILABLE", "/etc/nginx/sites-available"))
NGINX_ENABLED = Path(os.environ.get("OPS_MCP_NGINX_ENABLED", "/etc/nginx/sites-enabled"))
MAX_OUTPUT = 6000  # karakter; output panjang dipotong supaya konteks AI tidak penuh

logging.basicConfig(stream=sys.stderr, level=logging.INFO, format="%(levelname)s %(message)s")
log = logging.getLogger("ops-mcp")

mcp = MCPServer("ops")

NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.@-]{0,99}$")  # nama service/container
HOST_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9.-]{0,252}$")  # hostname atau IPv4
SITE_RE = re.compile(r"^[a-z0-9][a-z0-9.-]{0,99}$")  # nama file site Nginx

# Jaring terakhir. Pola seperti ini MUDAH diakali; perlindungan utama tetap
# user non-root, sudoers yang sempit, dan alat yang terstruktur.
BLOCKED_PATTERNS = [
    (re.compile(r"\bmkfs(\.\w+)?\b"), "memformat disk"),
    (re.compile(r"\bdd\b.*\bof=/dev/"), "menulis langsung ke perangkat disk"),
    (re.compile(r":\(\)\s*\{"), "fork bomb"),
    (re.compile(r"\b(shutdown|reboot|poweroff|halt)\b"), "mematikan server"),
    (re.compile(r"\b(curl|wget)\b[^|]*\|\s*(sudo\s+)?(ba|z|da)?sh\b"), "menjalankan skrip dari internet"),
    (re.compile(r">\s*/dev/sd[a-z]"), "menimpa perangkat disk"),
    (re.compile(r"\bchmod\s+(-R\s+)?777\s+/"), "membuka izin seluruh sistem"),
]


# ---------------------------------------------------------------- helper
def _dangerous_rm(command: str) -> bool:
    """True kalau perintah memakai rm pada path absolut di luar folder kerja/tmp, pada ~, atau pada '*'."""
    try:
        tokens = shlex.split(command)
    except ValueError:
        return True  # tanda kutip tidak lengkap: tolak saja
    for i, tok in enumerate(tokens):
        if tok.rsplit("/", 1)[-1] != "rm":
            continue
        for arg in tokens[i + 1:]:
            if arg in (";", "&&", "||", "|"):
                break
            if arg.startswith("-"):
                continue
            if arg.startswith("~") or arg in ("*", "/*"):
                return True
            if arg.startswith("/") and not (arg.startswith(f"{WORKDIR}/") or arg.startswith("/tmp/")):
                return True
    return False


def _now() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


def _audit(status: str, action: str, detail: str) -> None:
    """Catat satu baris ke audit log. Gagal menulis log tidak boleh menghentikan alat."""
    line = f"{_now()} {status:<8} {action} {detail}\n"
    try:
        with AUDIT_LOG.open("a", encoding="utf-8") as f:
            f.write(line)
    except OSError as e:
        log.warning("audit log tidak bisa ditulis: %s", e)


def _trim(text: str) -> str:
    if len(text) <= MAX_OUTPUT:
        return text
    return text[:MAX_OUTPUT] + f"\n... (dipotong, total {len(text)} karakter)"


async def _run(argv: list[str], timeout: int = 45, cwd: Path | None = None) -> dict:
    """Jalankan perintah TANPA shell, dengan batas waktu. Proses yang hang dibunuh."""
    try:
        proc = await asyncio.create_subprocess_exec(
            *argv,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
            stdin=asyncio.subprocess.DEVNULL,
            cwd=str(cwd) if cwd else None,
        )
    except FileNotFoundError:
        return {"ok": False, "code": 127, "stdout": "", "stderr": f"perintah tidak ditemukan: {argv[0]}"}
    try:
        out, err = await asyncio.wait_for(proc.communicate(), timeout)
    except asyncio.TimeoutError:
        proc.kill()
        await proc.wait()  # cegah proses zombie
        return {"ok": False, "code": -1, "stdout": "", "stderr": f"timeout setelah {timeout} detik"}
    return {
        "ok": proc.returncode == 0,
        "code": proc.returncode,
        "stdout": _trim(out.decode(errors="replace")),
        "stderr": _trim(err.decode(errors="replace")),
    }


def _format(res: dict) -> str:
    parts = [res["stdout"].rstrip()]
    if res["stderr"].strip():
        parts.append("[stderr]\n" + res["stderr"].rstrip())
    if not res["ok"]:
        parts.append(f"[exit code {res['code']}]")
    return "\n".join(p for p in parts if p) or "(tidak ada output)"


def _check_name(value: str, what: str) -> None:
    if not NAME_RE.fullmatch(value):
        raise ToolError(f"{what} tidak valid: {value!r}")


def _inside_workdir(path: str) -> Path:
    """Ubah path relatif/absolut jadi path di dalam WORKDIR, atau tolak."""
    p = Path(path)
    full = (p if p.is_absolute() else WORKDIR / p).resolve()
    if full != WORKDIR and WORKDIR not in full.parents:
        raise ToolError(f"path harus berada di dalam {WORKDIR}")
    return full


# ---------------------------------------------------------------- MELIHAT
@mcp.tool()
async def get_system_telemetry() -> str:
    """Ringkasan kesehatan server: beban CPU, memori, dan disk. Panggil ini dulu sebelum memasang aplikasi."""
    load, mem, disk, cpus = await asyncio.gather(
        _run(["cat", "/proc/loadavg"]),
        _run(["free", "-m"]),
        _run(["df", "-h", "/"]),
        _run(["nproc"]),
    )
    return (
        f"Jumlah CPU: {cpus['stdout'].strip()}\n"
        f"Load average (1/5/15 menit): {' '.join(load['stdout'].split()[:3])}\n\n"
        f"Memori (MB):\n{mem['stdout']}\nDisk:\n{disk['stdout']}"
    )


@mcp.tool()
async def investigate_kernel_panics() -> str:
    """Cari kejadian penting di log kernel: proses dibunuh OOM Killer, segfault, error disk/filesystem."""
    res = await _run(["sudo", "-n", "/usr/bin/dmesg", "-T"])
    if not res["ok"]:
        return "Log kernel tidak bisa dibaca:\n" + _format(res)
    pattern = re.compile(r"out of memory|killed process|oom-kill|segfault|ext4-fs error|i/o error|call trace|syn flooding", re.I)
    hits = [line for line in res["stdout"].splitlines() if pattern.search(line)]
    if not hits:
        return "Tidak ada kejadian penting di log kernel."
    return "Kejadian penting (maks. 30 terakhir):\n" + "\n".join(hits[-30:])


@mcp.tool()
async def analyze_service_bottleneck(service: str) -> str:
    """Lihat pemakaian CPU, memori, jumlah thread, dan file yang dibuka oleh satu service systemd."""
    _check_name(service, "nama service")
    pid_res = await _run(["systemctl", "show", "-p", "MainPID", "--value", service])
    pid = pid_res["stdout"].strip()
    if not pid or pid == "0":
        return f"Service {service} tidak sedang berjalan."
    ps = await _run(["ps", "-o", "pid,%cpu,%mem,rss,nlwp,etime,cmd", "-p", pid])
    try:
        fds = str(len(os.listdir(f"/proc/{pid}/fd")))
    except PermissionError:
        fds = "tidak bisa dibaca (proses milik user lain)"
    except FileNotFoundError:
        fds = "proses sudah berhenti"
    return f"{ps['stdout']}\nFile descriptor terbuka: {fds}"


@mcp.tool()
async def detect_network_anomalies() -> str:
    """Hitung koneksi TCP per status. SYN-RECV yang sangat banyak bisa menandakan SYN flood."""
    res = await _run(["ss", "-ant"])
    if not res["ok"]:
        return _format(res)
    counts: dict[str, int] = {}
    for line in res["stdout"].splitlines()[1:]:
        state = line.split(maxsplit=1)[0] if line.strip() else ""
        if state:
            counts[state] = counts.get(state, 0) + 1
    return "\n".join(f"{k:<12} {v}" for k, v in sorted(counts.items(), key=lambda x: -x[1])) or "Tidak ada koneksi."


@mcp.tool()
async def run_diagnostic_network(tool: Literal["ping", "dig", "traceroute", "curl_head"], target: str) -> str:
    """Jalankan diagnostik jaringan dari daftar yang diizinkan terhadap satu hostname atau IP."""
    if not HOST_RE.fullmatch(target):
        _audit("BLOCKED", "DIAGNOSTIC", f"{tool} {target!r}")
        return "Target ditolak: hanya hostname atau alamat IP."
    argv = {
        "ping": ["ping", "-c", "4", target],
        "dig": ["dig", "+short", target],
        "traceroute": ["traceroute", "-m", "15", target],
        "curl_head": ["curl", "-sI", "--max-time", "10", f"https://{target}"],
    }[tool]
    _audit("EXECUTED", "DIAGNOSTIC", shlex.join(argv))
    return _format(await _run(argv, timeout=30))


# ---------------------------------------------------------------- BERTINDAK
@mcp.tool()
async def manage_service(service: str, action: Literal["status", "logs", "restart", "stop"]) -> str:
    """Kelola service systemd. 'logs' = 50 baris log terakhir. restart/stop hanya untuk service yang diizinkan di sudoers."""
    _check_name(service, "nama service")
    if action == "status":
        res = await _run(["systemctl", "status", "--no-pager", "-l", service])
    elif action == "logs":
        res = await _run(["journalctl", "-u", service, "-n", "50", "--no-pager"])
    else:
        res = await _run(["sudo", "-n", "/usr/bin/systemctl", action, service])
        _audit("EXECUTED" if res["ok"] else "FAILED", "MANAGE_SERVICE", f"{action} {service}")
    return _format(res)


@mcp.tool()
async def manage_docker(
    action: Literal["ps", "stats", "logs", "restart", "compose_up", "compose_down"],
    target: str = "",
) -> str:
    """Kelola Docker. logs/restart: target = nama container. compose_up/compose_down: target = nama folder project di dalam folder kerja (berisi compose.yaml)."""
    if action == "ps":
        return _format(await _run(["docker", "ps", "-a", "--format", "table {{.Names}}\t{{.Image}}\t{{.Status}}\t{{.Ports}}"]))
    if action == "stats":
        return _format(await _run(["docker", "stats", "--no-stream"]))
    if not target:
        return f"Aksi {action} butuh target."
    if action in ("logs", "restart"):
        _check_name(target, "nama container")
        argv = ["docker", "logs", "--tail", "30", target] if action == "logs" else ["docker", "restart", target]
        res = await _run(argv)
        if action == "restart":
            _audit("EXECUTED" if res["ok"] else "FAILED", "DOCKER", f"restart {target}")
        return _format(res)
    project = _inside_workdir(target)
    if not (project / "compose.yaml").exists() and not (project / "docker-compose.yml").exists():
        return f"Tidak ada compose.yaml di {project}."
    argv = ["docker", "compose", "up", "-d"] if action == "compose_up" else ["docker", "compose", "down"]
    res = await _run(argv, timeout=300, cwd=project)
    _audit("EXECUTED" if res["ok"] else "FAILED", "DOCKER", f"{' '.join(argv[1:])} {project}")
    return _format(res)


@mcp.tool()
async def write_file(path: str, content: str) -> str:
    """Tulis file teks di dalam folder kerja (misalnya compose.yaml atau .env). Path di luar folder kerja ditolak. File bernama .env otomatis hanya bisa dibaca pemiliknya."""
    try:
        target = _inside_workdir(path)
    except ToolError as e:
        _audit("BLOCKED", "WRITE_FILE", path)
        return str(e)
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp = target.with_name(target.name + ".tmp")
    tmp.write_text(content, encoding="utf-8")
    os.chmod(tmp, 0o600 if target.name == ".env" else 0o644)
    os.replace(tmp, target)  # atomik: tidak pernah ada file setengah jadi
    _audit("EXECUTED", "WRITE_FILE", f"{target} ({len(content)} byte)")  # isi file tidak dicatat
    return f"Tersimpan: {target} ({len(content)} byte)"


@mcp.tool()
async def deploy_proxy_config(site_name: str, config: str) -> str:
    """Pasang config Nginx untuk satu site. Config diuji dengan 'nginx -t'; kalau gagal, kondisi lama dikembalikan dan pesan error dikirim balik. Nginx hanya di-reload kalau uji lolos."""
    if not SITE_RE.fullmatch(site_name):
        return "Nama site tidak valid: gunakan huruf kecil, angka, titik, dan tanda minus."
    target = NGINX_AVAILABLE / site_name
    link = NGINX_ENABLED / site_name
    old = target.read_text(encoding="utf-8") if target.exists() else None
    link_created = False

    tmp = target.with_name(target.name + ".tmp")
    tmp.write_text(config, encoding="utf-8")
    os.replace(tmp, target)
    if not link.exists():
        link.symlink_to(target)
        link_created = True

    test = await _run(["sudo", "-n", "/usr/sbin/nginx", "-t"])
    if not test["ok"]:
        if old is None:
            target.unlink(missing_ok=True)
        else:
            target.write_text(old, encoding="utf-8")
        if link_created:
            link.unlink(missing_ok=True)
        _audit("ROLLBACK", "DEPLOY_CONFIG", f"{site_name}: nginx -t gagal")
        return "Config DITOLAK dan kondisi lama dikembalikan. Pesan dari nginx -t:\n" + test["stderr"]

    reload = await _run(["sudo", "-n", "/usr/bin/systemctl", "reload", "nginx"])
    _audit("EXECUTED" if reload["ok"] else "FAILED", "DEPLOY_CONFIG", site_name)
    return "Config lolos uji dan Nginx sudah di-reload." if reload["ok"] else "Config lolos uji, tapi reload gagal:\n" + _format(reload)


@mcp.tool()
async def execute_guarded_shell(command: str) -> str:
    """Jalankan perintah shell di folder kerja, sebagai user non-root, batas waktu 120 detik. Perintah berbahaya diblokir. Pakai alat lain yang lebih spesifik kalau ada."""
    if _dangerous_rm(command):
        _audit("BLOCKED", "GUARDED_SHELL", command)
        return "DIBLOKIR oleh kebijakan keamanan (menghapus file di luar folder kerja). Perintah tidak dijalankan."
    for pattern, reason in BLOCKED_PATTERNS:
        if pattern.search(command):
            _audit("BLOCKED", "GUARDED_SHELL", command)
            return f"DIBLOKIR oleh kebijakan keamanan ({reason}). Perintah tidak dijalankan."
    _audit("EXECUTED", "GUARDED_SHELL", command)
    return _format(await _run(["bash", "-c", command], timeout=120, cwd=WORKDIR))


if __name__ == "__main__":
    log.info("server MCP 'ops' berjalan; folder kerja %s", WORKDIR)
    mcp.run()  # transport default: stdio
