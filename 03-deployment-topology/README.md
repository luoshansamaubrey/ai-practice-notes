# 同一套脱敏核心，单机与团队服务器两种部署：可插拔架构落地指南

> 读者能带走什么：调用拓扑（MCP stdio / 本地 server / A2A）怎么选、单机 MCP 服务器的完整实现与接入方法、团队服务器的 FastAPI 实现与部署命令，以及防绕过的最后一块砖。
> 关键词：数据安全、架构设计、MCP、FastAPI、部署拓扑、DLP

## 1. 痛点

前两篇的管道跑通了，但一个真问题浮出水面：**你的管道架在哪？**

- 单机自用：一台 PC，一个智能体，越轻越好——内存和 CPU 都是自己的。
- 团队共用：一台服务器，十几台 PC——对照表放哪？谁审计？密钥归谁管？

更尖锐的是第三个问题：前两篇的管道靠"大家约定都走这个工具"生效。**如果有人不约呢？** 直接把原文粘到网页版 AI，管道形同虚设。

## 2. 为什么不能直接干

**直觉做法一：单机和服务器各写一套。** 两份代码从此精神分裂，修 bug 修两遍，行为还慢慢漂移。

**直觉做法二：按单机最轻量做，团队场景凑合用。** 对照表分散在每台 PC 上，同一实体在不同机器上编号不同，跨机器协作时占位符互相不认，审计无从谈起。

**直觉做法三：用制度防绕过。** "请大家自觉走管道"——DLP 领域的一切实践都证明，没有技术手段兜底的制度是纸糊的。

## 3. 思路：核心不动，两层可插拔；调用拓扑按场景选

把管道拆成三层，差异只落在边缘两层：

```
core/        识别(AC自动机) · 替换 · 画像补偿 · 还原 · 校验 · 审计   ← 只有一份
transport/   StdioTransport | HTTPTransport                          ← 按部署选
vault/       LocalSQLiteVault | RemoteVaultClient                    ← 按部署选
```

**智能体调用拓扑怎么选**（这是落地前第一个要拍板的）：

| 拓扑 | 形态 | 什么时候选它 |
|---|---|---|
| **MCP stdio** | 管道作为智能体宿主的子进程，走进程管道 | 单机单智能体。零网络面、零端口管理，最轻 |
| **MCP over HTTP / 本地 server** | 独立服务挂在内网，多客户端共享 | 团队多人/多智能体共用一套对照表。一致性、审计、访问控制都集中 |
| **A2A** | 专职"脱敏智能体"，其他智能体委托调用 | 跨机器智能体生态成型之后。现在做是过度设计，接口预留即可 |

| | 单机部署 | 团队服务器部署 |
|---|---|---|
| 对照表 | 本机 SQLite | 服务器集中，PC 是瘦客户端 |
| 加密位置 | 进程内 | 服务器数据层 |
| 通道安全 | 进程管道天然安全 | TLS/mTLS + 令牌认证 + 集中审计 |
| 识别层预算 | 纯规则（AC 自动机单遍 O(n)） | 资源宽松，可加向量召回增强 |

**单机轻量化的三个关键决策**：①识别用 Aho-Corasick 自动机而不是 NER 模型——后者几百 MB 内存还持续吃 CPU，前者编译一次、单遍扫描、几乎零常驻开销；②按"一次一条提示词"的负载设计，整文处理加大小上限，不照搬大数据那套滑窗流式；③线程模型用单工作线程+有界队列，条件变量唤醒，别把线程池开满让风扇起飞。

## 4. 落地一：单机版 = MCP 服务器（stdio，零网络面）

单机场景下，管道就是一个 MCP 服务器，智能体宿主（Hermes / Claude Desktop / Cline 等）通过 stdio 直接调它的工具。完整实现（`mcp_server.py`，管道核心与前两篇同一套代码）：

```python
from mcp.server.fastmcp import FastMCP   # 注意：mcp 2.x 已改名，锁 mcp<2

mcp = FastMCP("data-egress")

@mcp.tool()
def register_entity(etype: str, true_value: str, aliases: list[str] | None = None) -> str:
    """登记敏感实体（project/customer），返回占位符。真值只存本地对照表。"""
    return vault.add(etype, true_value, aliases or [])

@mcp.tool()
def mask_text(text: str) -> str:
    """出域前脱敏：敏感实体→占位符，金额→区间。fail-closed。"""
    masked = masker.mask(text)
    masker.rescan(masked)          # 残留真值直接抛异常，不放行
    trip = masker.tripwire(masked)
    breaker.checkpoint(masked)     # 断点配额
    session.register_outbound(masked)
    return masked

@mcp.tool()
def restore_text(ai_text: str) -> str:
    """只还原本会话出域过的占位符；未知占位符保留并报警。"""
    ...

if __name__ == "__main__":
    mcp.run()
```

接入宿主就是一行配置的事（通用 MCP 宿主配置格式）：

```json
{
  "mcpServers": {
    "data-egress": {
      "command": "uv",
      "args": ["run", "--with", "mcp<2", "python",
               "<repo>/03-deployment-topology/code/mcp_server.py"]
    }
  }
}
```

宿主启动时拉起子进程，智能体从此多出三个工具：`register_entity` / `mask_text` / `restore_text`。验证过：`mcp.list_tools()` 三个工具全部注册成功。

## 5. 落地二：团队服务器 = 对照表服务化（FastAPI + 令牌 + 审计）

团队场景把对照表和管道架到服务器，PC 端只留瘦客户端。服务器（`vault_server.py`）：

```python
app = FastAPI(title="egress-vault", docs_url=None, redoc_url=None)  # 内网不开文档页

def auth(x_token: str = Header(default="")):
    if x_token not in TOKENS:
        raise HTTPException(status_code=401, detail="bad token")

@app.post("/mask")
def mask(body: Text, user: str = Header(default="", alias="X-Token")):
    user = auth(user)
    masked = masker.mask(body.text)
    try:
        masker.rescan(masked)
    except LeakBlocked:
        raise HTTPException(status_code=422, detail="残留真值检出，出域阻断")
    sessions[user].register_outbound(masked)      # 按用户隔离会话白名单
    audit(user, "mask", f"chars={len(masked)}")   # 集中审计：不记原文，只记判定
    return {"masked": masked, "tripwire": masker.tripwire(masked)}

@app.post("/restore")
def restore(body: Text, user: str = Header(default="", alias="X-Token")):
    ...
```

部署命令（Linux 生产挂 systemd；Windows 用 NSSM 注册成服务）：

```bash
export EGRESS_TOKEN=<团队令牌>
uv run --with fastapi --with "uvicorn[standard]" \
  uvicorn vault_server:app --host 0.0.0.0 --port 8300 \
  --ssl-certfile server.crt --ssl-keyfile server.key   # 内网 TLS；严格些上 mTLS 双向证书
```

PC 瘦客户端就是 requests 调 `/mask`、`/restore`，本地零真值存储。端到端验证（TestClient，6 条断言全绿）：无令牌 401 ✅、脱敏+金额区间化 ✅、还原正确 ✅、伪造占位符告警 ✅、审计落账 ✅。

一个真实的坑：FastAPI 在线程池里跑端点，SQLite 连接默认线程绑定，会直接 `ProgrammingError`——`connect(..., check_same_thread=False)` + WAL 模式解决，写多的话写路径加锁。

## 6. 落地三：防绕过与命名空间轮换

**约定工具防不住绕过**，真正有效的是在出口架**本地出站代理**——所有发向大模型 API 的请求都被代理拦截，所有 role（system/user/assistant/工具返回）全部过脱敏管道。这时候"走不走管道"不再是选择题。

**模型解耦是免费的副产品**：管道全部在模型之外，出域载体是纯文本 prompt——云端大模型和内网本地小模型走同一套管道，切换只改配置：

```python
@dataclass(frozen=True)
class LLMProvider:
    name: str
    endpoint: str
    key_env: str      # API key 只存环境变量名，不落盘
```

占位符跨会话一致是本地复用的刚需，但代价是云端服务方能按编号长期累积你的实体关系图。用**命名空间定期轮换**缓解——每个周期换一批编号，云端累积的关系图随周期清零：

```python
class NamespaceMapper:
    """轮换只换"外衣"：本地对照表不动，出域令牌按周期用 HMAC 确定性重编号。"""
    def outward(self, ph: str) -> str:
        n = int(hmac.new(self.ns.encode(), ph.encode(),
                         hashlib.sha256).hexdigest(), 16) % 900 + 100
        return f"[{ph[1:5]}_{n:03d}]"
```

验证点（8 条断言全绿）：不同周期令牌不同 ✅、周期内引用一致 ✅、旧周期令牌永久拒识 ✅。

## 7. 边界与降级

- **MCP stdio 管不了宿主外的路**：它只保证"用宿主的人走管道"。浏览器直接粘网页版防不住——所以要 §6 的出站代理兜底。
- **轮换的代价**：跨周期还原历史稿需要保留旧周期映射，轮换周期别短于成稿周期。
- **本地代理是最后的防线，也是最重的组件**：TLS 拦截需要装本地 CA 证书，团队部署时是运维负担；只代理大模型 API 域名可以把面收窄。
- **900 个编号槽**：轮换映射在实体数接近槽位时会碰撞，正式版加碰撞检测重掷。

## 8. 小结

一句话：**核心写一份，边缘可插拔；单机用 MCP stdio 一行配置接入，团队用 FastAPI 把对照表服务化，防绕过靠出口代理不靠自觉。** 至此三篇连成一个完整闭环：管道主干（篇一）→ 补偿与校验（篇二）→ 部署与通道（篇三）。

---

*示例数据均为仿真数据。配套代码全开源：<https://github.com/luoshansamaubrey/ai-practice-notes> （本篇对应 `03-deployment-topology` 目录，含 MCP 服务器与 FastAPI 服务器完整实现，断言全绿）。系列前两篇见 `01`、`02` 目录。*
