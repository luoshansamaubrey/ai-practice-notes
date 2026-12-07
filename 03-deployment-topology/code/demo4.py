"""文章三落地代码验证：MCP 服务器工具注册 + 团队服务器端到端（TestClient）。

跑法:
  uv run --with mcp --with fastapi --with httpx python src/demo4.py
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

passed, failed = [], []


def check(name, cond, detail=""):
    (passed if cond else failed).append(name)
    print(f"  {'PASS' if cond else 'FAIL'}  {name}" + (f"  | {detail}" if detail and not cond else ""))


def main():
    print("== 1. MCP 服务器（stdio 单机形态）==")
    import asyncio
    import mcp_server
    tools = asyncio.run(mcp_server.mcp.list_tools())
    names = {t.name for t in tools}
    check("MCP 三工具注册", names == {"register_entity", "mask_text", "restore_text"}, f"got={names}")

    print("\n== 2. 团队服务器（FastAPI 集中形态）==")
    from fastapi.testclient import TestClient
    import vault_server
    c = TestClient(vault_server.app)
    H = {"X-Token": "dev-token"}

    check("无令牌 401", c.post("/mask", json={"text": "x"}).status_code == 401)
    # 服务器端先登记（通过 vault 直登，demo 简化；正式版有 /register 接口+权限分级）
    ph_p = vault_server.vault.add("project", "星海计划", aliases=["星海"])
    ph_c = vault_server.vault.add("customer", "华远集团")
    vault_server.masker.__init__(vault_server.vault.patterns())  # 重建 AC（含新实体）

    r = c.post("/mask", json={"text": "星海计划由华远集团验收，合同额 350 万元。"}, headers=H)
    masked = r.json()["masked"]
    check("mask 脱敏+区间化", ph_p in masked and ph_c in masked and "百万级" in masked and "350" not in masked,
          f"got={masked}")
    r2 = c.post("/restore", json={"text": f"{ph_p} 由 {ph_c} 验收，{ph_p} 状态良好。"}, headers=H)
    body = r2.json()
    check("restore 还原正确", "星海计划" in body["restored"] and "华远集团" in body["restored"])
    r3 = c.post("/restore", json={"text": "[PROJ_999] 的预算也报了。"}, headers=H)
    check("伪造占位符告警", r3.json()["alarms"] == ["[PROJ_999]"])
    audit_log = open(os.path.join(vault_server.DATA, "audit.log"), encoding="utf-8").read()
    check("集中审计落账", "mask" in audit_log and "restore" in audit_log)

    print(f"\n===== 结果: {len(passed)} PASS, {len(failed)} FAIL =====")
    if failed:
        print("FAILED:", failed)
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
