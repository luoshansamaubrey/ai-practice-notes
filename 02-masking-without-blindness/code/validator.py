"""校验层：还原后对账。两级校验——反查一致性 + 事实库规则。

抓的不只是还原错误，更是 AI 幻觉（AI 编一个"看着合理"的金额/配对，事实库直接对出来）。
不通过 → 标红人工复核，不静默放行。
"""
import re

PH_RE = re.compile(r"\[(?:PROJ|CUST)_\d{3}\]")
AMOUNT_RE = re.compile(r"(\d+(?:\.\d+)?)\s*(亿|万)(?:元|人民币|圆|块)?")


def _to_wan(value: float, unit: str) -> float:
    return value * 10000 if unit == "亿" else value


class Validator:
    """就近归因启发式：实体真值后 40 字内的金额记到该实体头上（demo 简化，正式版用词法/依存）。"""

    WINDOW = 40

    def __init__(self, vault, factbase):
        self.vault = vault
        self.fb = factbase

    def check(self, restored_text: str) -> list:
        violations = []
        # 第一级：反查一致性——还原后不得残留任何占位符
        leftover = PH_RE.findall(restored_text)
        for ph in leftover:
            violations.append(f"占位符残留未还原: {ph}")

        # 第二级：事实库规则
        for ph, _ in self._iter_entities():
            rng = self.fb.amount_range(ph)
            if rng:
                violations += self._check_amounts(restored_text, ph, rng)
        violations += self._check_pairings(restored_text)
        return violations

    def _iter_entities(self):
        for ph in self.fb.constraints.get("amount_ranges", {}):
            yield ph, self.vault.resolve(ph)

    def _check_amounts(self, text: str, ph: str, rng) -> list:
        true = self.vault.resolve(ph)
        if not true:
            return []
        out = []
        for m in re.finditer(re.escape(true), text):
            window = text[m.end():m.end() + self.WINDOW]
            for am in AMOUNT_RE.finditer(window):
                wan = _to_wan(float(am.group(1)), am.group(2))
                if not (rng[0] <= wan <= rng[1]):
                    out.append(
                        f"金额越界: {true} 就近金额 {am.group(1)}{am.group(2)}"
                        f"（{wan:.0f}万）超出事实库区间 {rng[0]}~{rng[1]}万"
                    )
        return out

    def _check_pairings(self, text: str) -> list:
        out = []
        pairings = self.fb.constraints.get("pairings", {})
        cust_true = {ph: self.vault.resolve(ph) for ph in pairings}
        # 收集所有项目真值 -> 占位符
        proj_of = {}
        for phs in pairings.values():
            for p in phs:
                t = self.vault.resolve(p)
                if t:
                    proj_of[t] = p
        for cust_ph, allowed in pairings.items():
            ct = cust_true.get(cust_ph)
            if not ct:
                continue
            for m in re.finditer(re.escape(ct), text):
                window = text[m.end():m.end() + self.WINDOW]
                for proj_true, proj_ph in proj_of.items():
                    if proj_true in window and proj_ph not in allowed:
                        out.append(f"配对冲突: {ct} 与 {proj_true} 在事实库中无配对关系")
        return out
