"""Uji server MCP tanpa AI: daftar alat, lalu panggil beberapa alat yang aman.

Jalankan di VPS sebagai user opsmcp:
  sudo -u opsmcp /opt/ops-mcp/.venv/bin/python /opt/demo/tes_alat.py
"""
import asyncio
import os
import sys

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

SERVER = sys.argv[1] if len(sys.argv) > 1 else "/opt/ops-mcp/server.py"


async def main() -> None:
    params = StdioServerParameters(command=sys.executable, args=[SERVER], env=dict(os.environ))
    async with stdio_client(params) as (read, write):
        async with ClientSession(read, write) as session:
            await session.initialize()
            tools = (await session.list_tools()).tools
            print(f"{len(tools)} alat terdaftar:", ", ".join(t.name for t in tools))

            async def call(name: str, **args) -> None:
                result = await session.call_tool(name, args)
                text = result.content[0].text if result.content else ""
                print(f"\n--- {name} {args or ''}\n{text[:600]}")

            await call("get_system_telemetry")
            await call("investigate_kernel_panics")  # menguji izin sudo dmesg
            await call("write_file", path="tes/halo.txt", content="halo dari tes_alat.py\n")
            await call("write_file", path="../di-luar.txt", content="harus ditolak")
            await call("execute_guarded_shell", command="cat tes/halo.txt && rm -r tes")
            await call("manage_docker", action="ps")


asyncio.run(main())
