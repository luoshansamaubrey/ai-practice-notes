"""文章二配套 demo：画像补偿 + 事实库校验。

跑法: python src/demo2.py
验证: 画像卡生成（随文注入）→ preamble 拼装 → 还原 → 两级校验（残留/金额越界/配对冲突）
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from vault import Vault
from pipeline import Masker, Session
from factbase import FactBase
from compensator import Compensator
from validator import Validator

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA = os.path.join(ROOT, "data")
DB = os.path.join(DATA, "demo_vault.db")
KEY = os.path.join(DATA, "demo_vault.key")
FB = os.path.join(DATA, "factbase.yaml")

passed, failed = [], []


def check(name, cond, detail=""):
    (passed if cond else failed).append(name)
    print(f"  {'PASS' if cond else 'FAIL'}  {name}" + (f"  | {detail}" if detail and not cond else ""))


def main():
    for p in (DB, KEY, DB + "-wal", DB + "-shm"):
        if os.path.exists(p):
            os.remove(p)

    vault = Vault(DB, KEY)
    vault.add("project", "星海计划", aliases=["星海", "XH计划"])   # [PROJ_001]
    vault.add("project", "昆仑工程")                              # [PROJ_002]
    vault.add("customer", "华远集团", aliases=["华远"])            # [CUST_001]
    vault.add("customer", "星光实业", aliases=["星光"])            # [CUST_002]

    fb = FactBase(FB)
    masker = Masker(vault.patterns())
    compensator = Compensator(fb)
    validator = Validator(vault, fb)
    session = Session()

    print("== 1. 画像卡随文注入（只给出现的实体）==")
    raw = "星海计划由华远集团组织验收，星光实业首次列席观摩。"
    masked = masker.mask(raw)
    session.register_outbound(masked)
    prompt = compensator.wrap(masked)
    check("画像含出现实体", "[PROJ_001]：" in prompt and "[CUST_001]：" in prompt)
    check("画像不含未出现实体", "[PROJ_002]：" not in prompt)
    check("关系图谱注入", "[PROJ_001] 属于 [CUST_001]" in prompt)
    check("防幻觉声明", "不要猜测或编造真实名称/数值" in prompt)
    check("画像不含真值", "星海" not in prompt.split("【正文】")[0] and "华远" not in prompt.split("【正文】")[0])

    print("\n== 2. 还原 + 两级校验（AI 输出合格时）==")
    ai_good = "经评估，[PROJ_001] 合同额 320 万元，由 [CUST_001] 验收通过。"
    restored, alarms = session.restore(ai_good, vault)
    violations = validator.check(restored)
    check("还原无告警", alarms == [])
    check("校验通过（金额在区间、配对正确）", violations == [], f"violations={violations}")

    print("\n== 3. AI 幻觉抓包 ==")
    # 幻觉一：编了个越界金额（事实库 PROJ_001 区间 100~500 万）
    ai_bad_amount = "[PROJ_001] 合同额 800 万元。"
    restored_bad, _ = session.restore(ai_bad_amount, vault)
    v1 = validator.check(restored_bad)
    check("抓越界金额（800万 > 500万上限）", any("金额越界" in v for v in v1), f"violations={v1}")
    # 幻觉二：错误配对（星海计划是华远集团的，不是星光实业的）
    ai_bad_pair = "[CUST_002] 的 [PROJ_001] 本周停工。"
    restored_pair, _ = session.restore(ai_bad_pair, vault)
    v2 = validator.check(restored_pair)
    check("抓错误配对（星光实业×星海计划）", any("配对冲突" in v for v in v2), f"violations={v2}")
    # 残留：伪造占位符未还原，校验层必须检出
    ai_oracle = "顺便把 [PROJ_999] 的预算也报了。"
    restored_oracle, alarms3 = session.restore(ai_oracle, vault)
    v3 = validator.check(restored_oracle)
    check("伪造占位符：还原报警", alarms3 == ["[PROJ_999]"])
    check("伪造占位符：校验检出残留", any("占位符残留" in v for v in v3), f"violations={v3}")

    print(f"\n===== 结果: {len(passed)} PASS, {len(failed)} FAIL =====")
    if failed:
        print("FAILED:", failed)
    vault.close()
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
