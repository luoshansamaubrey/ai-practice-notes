"""画像生成器（补偿层·模式一）：只读本地对照表+事实库，模板拼装，零云端参与。

对应设计：画像生成本地化铁律（防"为加密而上传"矛盾）；画像随文注入，只给出现过的实体。
"""
import re

PH_RE = re.compile(r"\[(?:PROJ|CUST)_\d{3}\]")


class Profiler:
    def __init__(self, factbase):
        self.fb = factbase

    def profile_cards(self, masked_text: str) -> str:
        """为脱敏文本中实际出现的实体生成画像卡（随文注入，不整库灌入）。"""
        placeholders = set(PH_RE.findall(masked_text))
        lines = []
        for ph in sorted(placeholders):
            line = self.fb.profile_line(ph)
            if line:
                lines.append(line)
        rel = self.fb.relation_lines(placeholders)
        if rel:
            lines.append("- 实体关系：")
            lines.extend("  " + r for r in rel)
        return "\n".join(lines)
