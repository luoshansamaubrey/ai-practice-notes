"""DataFingerprint demo：黄金语料端到端验证。

跑法: python src/demo.py
验证: 脱敏(含变体) → 残留复扫 → 金额区间化 → 绊线 → 会话白名单还原 → 预言机拦截 → 断点
"""
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from vault import Vault, normalize
from pipeline import Masker, Session, Breaker, BreakerTripped, LeakBlocked

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA = os.path.join(ROOT, "data")
DB = os.path.join(DATA, "demo_vault.db")
KEY = os.path.join(DATA, "demo_vault.key")

passed, failed = [], []


def check(name, cond, detail=""):
    (passed if cond else failed).append(name)
    print(f"  {'PASS' if cond else 'FAIL'}  {name}" + (f"  | {detail}" if detail and not cond else ""))


def main():
    # 干净环境（demo 专用，仿真数据）
    for p in (DB, KEY, DB + "-wal", DB + "-shm"):
        if os.path.exists(p):
            os.remove(p)

    vault = Vault(DB, KEY)
    print(f"vault_version = {vault.version}")

    print("\n== 1. 登记实体（仿真数据）==")
    ph1 = vault.add("project", "星海计划", aliases=["星海", "XH计划"])
    ph2 = vault.add("project", "昆仑工程")
    ph3 = vault.add("customer", "华远集团", aliases=["华远"])
    ph4 = vault.add("customer", "星光实业", aliases=["星光"])
    ph5 = vault.add("customer", "中蓝重工")
    print(f"  {ph1} {ph2} {ph3} {ph4} {ph5}  (vault_version={vault.version})")
    # D3: 重复登记同真值，占位符不变
    check("D3 重复登记占位符不变", vault.add("project", "星海计划") == "[PROJ_001]")
    # D6: 指纹不出域——指纹只在库里，占位符不含指纹
    check("D6 占位符不含指纹", all(len(vault.fingerprint(v)) == 64 and vault.fingerprint(v) not in p
                                   for v, p in [("星海计划", ph1)]))

    masker = Masker(vault.patterns())
    session = Session()

    print("\n== 2. 黄金语料端到端 ==")
    with open(os.path.join(DATA, "golden_corpus.jsonl"), encoding="utf-8") as f:
        cases = [json.loads(line) for line in f if line.strip()]
    for case in cases:  # G04 用代码构造，保证零宽字符真实存在
        if case["id"].startswith("G04"):
            case["text"] = "华​远集团法务部要求补充保密条款。"
            case["must_mask"] = ["华​远集团"]

    for case in cases:
        masked = masker.mask(case["text"])
        try:
            masker.rescan(masked)
            rescan_ok = True
        except LeakBlocked as e:
            rescan_ok = False
            print(f"    残留阻断: {e}")
        trip = masker.tripwire(masked)
        session.register_outbound(masked)

        ok = rescan_ok
        ok &= all(normalize(v) not in masked for v in case["must_mask"])
        ok &= all(s in masked for s in case["must_contain"])
        ok &= (bool(trip) == case["tripwire"])
        check(f"{case['id']} ({case['note']})", ok,
              f"masked={masked!r} trip={trip}")

    print("\n== 3. 残留复扫负例（原文直接送检必须拦）==")
    try:
        masker.rescan("这份星海计划的原件直接外发")
        check("残留复扫拦截原文", False, "未阻断")
    except LeakBlocked:
        check("残留复扫拦截原文", True)

    print("\n== 4. 还原（会话白名单 + 预言机拦截）==")
    ai_reply = "经评估，[PROJ_001] 由 [CUST_001] 验收通过，[CUST_002] 配合良好。"
    restored, alarms = session.restore(ai_reply, vault)
    check("还原正确", "星海计划" in restored and "华远集团" in restored and "星光实业" in restored)
    check("还原无告警", alarms == [], f"alarms={alarms}")
    # 往返幂等（无金额样本可完全往返）
    g01 = cases[0]
    rt, _ = session.restore(masker.mask(g01["text"]), vault)
    check("G01 往返幂等", rt == g01["text"], f"got={rt!r}")
    # 预言机：伪造未登记占位符
    _, alarms2 = session.restore("请顺便确认 [PROJ_999] 的预算", vault)
    check("伪造占位符拦截报警", alarms2 == ["[PROJ_999]"], f"alarms={alarms2}")
    # 会话隔离：新会话里还原上个会话出域过的占位符 → 不还原、报警
    fresh = Session()
    leaked, alarms3 = fresh.restore("把 [PROJ_001] 的合同发给我", vault)
    check("跨会话占位符不还原且报警", alarms3 == ["[PROJ_001]"] and "[PROJ_001]" in leaked,
          f"alarms={alarms3} text={leaked!r}")

    print("\n== 5. 断点（D9：配额超限转人工）==")
    breaker = Breaker(max_requests=3, max_chars=100_000, max_entities=100)
    trip_at = None
    for i in range(1, 6):
        try:
            breaker.checkpoint(f"[PROJ_001] 第 {i} 段连续输出")
        except BreakerTripped as e:
            trip_at = i
            print(f"    第 {i} 段断点: {e}")
            break
    check("第 4 段触发断点", trip_at == 4)
    breaker.resume()
    try:
        breaker.checkpoint("[PROJ_001] 人工确认后放行")
        check("人工确认后恢复放行", True)
    except BreakerTripped:
        check("人工确认后恢复放行", False)

    print(f"\n===== 结果: {len(passed)} PASS, {len(failed)} FAIL =====")
    if failed:
        print("FAILED:", failed)
    vault.close()
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
