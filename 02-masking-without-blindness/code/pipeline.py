"""脱敏管道：AC 自动机识别替换 + 金额区间化 + 残留复扫 + 绊线 + 还原 + 断点。

对应设计：D7 闸门双检查 / D8 金额区间化 / D9 断点 / 占位符预言机防护（会话白名单还原）。
v1 整文处理（P2 修正：不做滑窗流式，负载是一次一条提示词）。
"""
import re
from collections import deque

from vault import normalize, normalize_map


# ---------- Aho-Corasick（本机轻量化核心：单遍 O(n)，无外部依赖） ----------

class AC:
    def __init__(self):
        self.nxt = [{}]
        self.fail = [0]
        self.out = [[]]

    def add(self, word: str, tag: str):
        s = 0
        for ch in word:
            if ch in self.nxt[s]:
                s = self.nxt[s][ch]
            else:
                self.nxt[s][ch] = s = len(self.nxt)
                self.nxt.append({})
                self.fail.append(0)
                self.out.append([])
        self.out[s].append((word, tag))

    def build(self):
        q = deque(self.nxt[0].values())
        while q:
            r = q.popleft()
            for ch, s in self.nxt[r].items():
                q.append(s)
                f = self.fail[r]
                while f and ch not in self.nxt[f]:
                    f = self.fail[f]
                self.fail[s] = self.nxt[f].get(ch, 0)
                self.out[s] += self.out[self.fail[s]]

    def scan(self, text: str):
        """产出 (start, end, word, tag) 全部匹配。"""
        s = 0
        for i, ch in enumerate(text):
            while s and ch not in self.nxt[s]:
                s = self.fail[s]
            s = self.nxt[s].get(ch, 0)
            for word, tag in self.out[s]:
                yield (i - len(word) + 1, i + 1, word, tag)


# ---------- 金额区间化（D8：不走占位符，按 L 等级自动降级） ----------

AMOUNT_RE = re.compile(r"(\d+(?:\.\d+)?)\s*(亿|万)(?:元|人民币|圆|块)?")


def _bucket(value: float, unit: str) -> str:
    wan = value * 10000 if unit == "亿" else value
    if wan >= 10000:
        return "亿级"
    if wan >= 1000:
        return "千万级"
    if wan >= 100:
        return "百万级"
    if wan >= 10:
        return "十万级"
    return "万级"


def intervalize_amounts(text: str) -> str:
    return AMOUNT_RE.sub(lambda m: _bucket(float(m.group(1)), m.group(2)), text)


# ---------- 脱敏器 ----------

class LeakBlocked(Exception):
    """fail-closed：残留复扫命中真值，阻断出域。"""


class Masker:
    def __init__(self, patterns: dict):
        """patterns: 归一化变体 -> 占位符"""
        self.ac = AC()
        for variant, ph in patterns.items():
            self.ac.add(variant, ph)
        self.ac.build()
        self._variant_of = patterns

    def mask(self, raw_text: str) -> str:
        """温和归一化定位 → AC 识别 → 最长优先不重叠替换（在原文坐标系）→ 金额区间化。

        归一化只用于"找"，替换落在原文上——未命中部分（含全角标点）逐字节保留，
        保证无金额样本能完全往返幂等。"""
        norm, idx = normalize_map(raw_text)
        matches = sorted(self.ac.scan(norm), key=lambda m: (m[0], -(m[1] - m[0])))
        out, cursor = [], 0
        for start, end, _word, ph in matches:
            o_start = idx[start]
            o_end = idx[end - 1] + 1
            if o_start < cursor:  # 与已选匹配重叠，跳过
                continue
            out.append(raw_text[cursor:o_start])
            out.append(ph)
            cursor = o_end
        out.append(raw_text[cursor:])
        return intervalize_amounts("".join(out))

    def rescan(self, masked_text: str):
        """残留复扫（D7 第一道）：脱敏后文本里不得再命中任何真值。"""
        hits = [(w, ph) for _, _, w, ph in self.ac.scan(normalize(masked_text))]
        if hits:
            raise LeakBlocked(f"残留真值检出，出域阻断: {[(w, ph) for w, ph in hits]}")

    ORG_RE = re.compile(r"[一-龥]{2,12}?(?:公司|集团|银行|研究院|工厂)")
    _STOP = "和与及同向对从在为是有要把被让给于到"

    def tripwire(self, masked_text: str) -> list:
        """专有名词绊线（D7 第二道）：找带组织后缀但未登记的候选名，切掉前文噪声。"""
        hits = []
        for m in self.ORG_RE.finditer(masked_text):
            seg = m.group(0)
            idx = max((seg.rfind(c) for c in self._STOP), default=-1)
            if idx >= 0:
                seg = seg[idx + 1:]
            if len(seg) >= 3 and not seg.startswith("[") and seg not in hits:
                hits.append(seg)
        return hits


# ---------- 还原器（会话白名单，防占位符预言机） ----------

PH_RE = re.compile(r"\[(?:PROJ|CUST)_\d{3}\]")


class Session:
    """一次出域会话：记录实际出域过的占位符，只还原这些。"""

    def __init__(self):
        self.used = set()

    def register_outbound(self, masked_text: str):
        self.used.update(PH_RE.findall(masked_text))

    def restore(self, ai_text: str, vault) -> tuple:
        """返回 (还原文本, 告警列表)。未出域过/未登记的占位符不还原、报警。"""
        alarms = []

        def rep(m):
            ph = m.group(0)
            if ph in self.used:
                true = vault.resolve(ph)
                if true is not None:
                    return true
            alarms.append(ph)
            return ph

        return PH_RE.sub(rep, ai_text), alarms


# ---------- 断点器（D9：会话级出域配额，超限断点转人工） ----------

class BreakerTripped(Exception):
    pass


class Breaker:
    def __init__(self, max_requests=50, max_chars=200_000, max_entities=200):
        self.limits = dict(requests=max_requests, chars=max_chars, entities=max_entities)
        self.used = dict(requests=0, chars=0, entities=0)
        self.tripped = False

    def checkpoint(self, masked_text: str):
        if self.tripped:
            raise BreakerTripped("断点未解除：等待人工确认（大批量连续出域保护）")
        self.used["requests"] += 1
        self.used["chars"] += len(masked_text)
        self.used["entities"] += len(PH_RE.findall(masked_text))
        for k, limit in self.limits.items():
            if self.used[k] > limit:
                self.tripped = True
                raise BreakerTripped(f"出域配额超限[{k}] {self.used[k]}/{limit}，已断点，转人工确认")

    def resume(self):
        """人工确认后复位。"""
        self.tripped = False
        self.used = dict(requests=0, chars=0, entities=0)
