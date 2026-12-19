"""Aplikasi palsu untuk Demo 2: memorinya terus naik sampai dimatikan systemd."""
import time

print("leaky-api v0.3 started", flush=True)
cache = []
while True:
    cache.append("x" * 20 * 1024 * 1024)  # +20 MB tiap detik, tidak pernah dilepas
    print(f"cache size: {len(cache) * 20} MB", flush=True)
    time.sleep(1)
