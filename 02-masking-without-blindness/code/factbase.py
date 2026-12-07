"""合理事实库加载（一库两用：画像生成 + 还原校验，同源不打架）。"""
import yaml


class FactBase:
    def __init__(self, path: str):
        with open(path, encoding="utf-8") as f:
            self.raw = yaml.safe_load(f)
        self.profiles = self.raw.get("profiles", {})
        self.relations = self.raw.get("relations", [])
        self.constraints = self.raw.get("constraints", {})

    def profile_line(self, placeholder: str) -> str:
        p = self.profiles.get(placeholder)
        if not p:
            return ""
        return f"- {placeholder}：" + p["template"].format(**p.get("vars", {}))

    def relation_lines(self, placeholders: set) -> list:
        out = []
        for r in self.relations:
            if r["subject"] in placeholders and r["object"] in placeholders:
                out.append(f"- {r['subject']} {r['predicate']} {r['object']}")
        return out

    def amount_range(self, placeholder: str):
        r = self.constraints.get("amount_ranges", {}).get(placeholder)
        return tuple(r) if r else None

    def allowed_projects(self, customer_ph: str) -> list:
        return self.constraints.get("pairings", {}).get(customer_ph, [])
