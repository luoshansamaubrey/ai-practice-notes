"""MCP 版脱敏管道（单机部署形态）：管道暴露为 MCP 工具，任何 MCP 宿主都能调。

传输=stdio（本机零网络面）；对照表=本机 SQLite；管道核心与 demo 完全同一份。

宿主配置（Claude Desktop / 通用 MCP 宿主写法）：
{
  "mcpServers": {
    "data-egress": {
      "command": "uv",
      "args": ["run", "--with", "mcp<2", "python",
               "<repo>/03-deployment-topology/code/mcp_server.py"]
    }
  }
}
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from mcp.server.fastmcp import FastMCP

from vault import Vault
from pipeline import Masker, Session, Breaker

DATA = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "data")
os.makedirs(DATA, exist_ok=True)

vault = Vault(os.path.join(DATA, "mcp_vault.db"), os.path.join(DATA, "mcp_vault.key"))
masker = Masker(vault.patterns())
session = Session()
breaker = Breaker()

mcp = FastMCP("data-egress")


@mcp.tool()
def register_entity(etype: str, true_value: str, aliases: list[str] | None = None) -> str:
    """登记敏感实体（project/customer），返回占位符。真值只存本地对照表。"""
    return vault.add(etype, true_value, aliases or [])


@mcp.tool()
def mask_text(text: str) -> str:
    """出域前脱敏：敏感实体→占位符，金额→区间。fail-closed，残留即阻断。"""
    masked = masker.mask(text)
    masker.rescan(masked)           # 命中真值直接抛异常，不放行
    trip = masker.tripwire(masked)
    breaker.checkpoint(masked)      # 断点配额
    session.register_outbound(masked)
    if trip:
        return f"[绊线预警：未登记实体 {trip}，请人工确认后再发]\n{masked}"
    return masked


@mcp.tool()
def restore_text(ai_text: str) -> str:
    """还原：只还原本会话出域过的占位符；未知占位符保留并报警（防预言机）。"""
    restored, alarms = session.restore(ai_text, vault)
    if alarms:
        return restored + f"\n[告警：未识别占位符 {alarms}，已保留未还原]"
    return restored


if __name__ == "__main__":
    mcp.run()
