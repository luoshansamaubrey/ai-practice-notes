"""团队服务器部署形态：对照表服务化（FastAPI）+ 令牌认证 + 集中审计。

PC 端是瘦客户端（RemoteVaultClient），真值只在服务器；通道上 TLS/mTLS（见文章部署节）。
运行: uv run --with fastapi --with "uvicorn[standard]" uvicorn vault_server:app --port 8300
认证: 请求头 X-Token（demo 用环境变量 EGRESS_TOKEN，正式版接团队 SSO/证书）
"""
import os
import sys
import time
from collections import defaultdict

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel

from vault import Vault
from pipeline import Masker, Session, LeakBlocked

DATA = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "data")
os.makedirs(DATA, exist_ok=True)

TOKENS = {os.environ.get("EGRESS_TOKEN", "dev-token"): "dev-user"}

vault = Vault(os.path.join(DATA, "srv_vault.db"), os.path.join(DATA, "srv_vault.key"))
masker = Masker(vault.patterns())
sessions = defaultdict(Session)   # 按 token 隔离会话白名单

app = FastAPI(title="egress-vault", docs_url=None, redoc_url=None)  # 内网服务不开文档页


def auth(x_token: str = Header(default="")):
    if x_token not in TOKENS:
        raise HTTPException(status_code=401, detail="bad token")
    return TOKENS[x_token]


def audit(user: str, action: str, detail: str):
    # demo 写文件；正式版写 SQLite 审计表（只记哈希/令牌清单/判定，不记原文）
    with open(os.path.join(DATA, "audit.log"), "a", encoding="utf-8") as f:
        f.write(f"{time.strftime('%Y-%m-%d %H:%M:%S')} {user} {action} {detail}\n")


class Text(BaseModel):
    text: str


@app.post("/mask")
def mask(body: Text, user: str = Header(default="", alias="X-Token")):
    user = auth(user)
    masked = masker.mask(body.text)
    try:
        masker.rescan(masked)
    except LeakBlocked as e:
        audit(user, "mask", f"BLOCKED {e}")
        raise HTTPException(status_code=422, detail="残留真值检出，出域阻断")
    trip = masker.tripwire(masked)
    sessions[user].register_outbound(masked)
    audit(user, "mask", f"chars={len(masked)} trip={trip}")
    return {"masked": masked, "tripwire": trip}


@app.post("/restore")
def restore(body: Text, user: str = Header(default="", alias="X-Token")):
    user = auth(user)
    restored, alarms = sessions[user].restore(body.text, vault)
    audit(user, "restore", f"alarms={alarms}")
    return {"restored": restored, "alarms": alarms}


@app.get("/health")
def health():
    return {"ok": True, "entities": vault.count(), "vault_version": vault.version}
