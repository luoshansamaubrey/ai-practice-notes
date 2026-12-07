"""命名空间轮换：每个周期给占位符换一批编号，云端按编号累积的关系图随周期清零。

设计背景（zcode P1-6，老公终裁）：占位符跨会话一致是本地复用刚需，代价是云端可链接；
缓解=定期轮换。轮换只换"外衣"（出域令牌），本地对照表真值映射不动；
映射对每个命名空间确定性可复算（HMAC 排序），无需额外存储。
注意：900 个编号槽，实体数远小于槽位时碰撞可忽略；正式版加碰撞检测重掷。
"""
import hashlib
import hmac
import re

PH_RE = re.compile(r"\[(PROJ|CUST)_\d{3}\]")


class NamespaceMapper:
    def __init__(self, namespace: str):
        self.ns = namespace
        self._forward = {}   # 基础占位符 -> 本周期出域令牌
        self._backward = {}  # 反向

    def outward(self, ph: str) -> str:
        if ph in self._forward:
            return self._forward[ph]
        m = PH_RE.fullmatch(ph)
        n = int(hmac.new(self.ns.encode(), ph.encode(), hashlib.sha256).hexdigest(), 16) % 900 + 100
        token = f"[{m.group(1)}_{n:03d}]"
        self._forward[ph] = token
        self._backward[token] = ph
        return token

    def inward(self, token: str):
        """本周期出域过的令牌 → 基础占位符；非本周期令牌返回 None（按未知占位符处理）。"""
        return self._backward.get(token)

    def wrap_text(self, masked_text: str) -> str:
        """脱敏文本 → 本周期出域形态（基础占位符换成周期令牌）。"""
        return PH_RE.sub(lambda m: self.outward(m.group(0)), masked_text)
