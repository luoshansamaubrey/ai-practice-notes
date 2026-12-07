"""文章三配套 demo：Provider 抽象 + 命名空间轮换。

跑法: python src/demo3.py
验证: provider 切换零改管道；不同周期出域令牌不同；周期内往返正确；跨周期令牌拒识
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from provider import get_provider, REGISTRY
from rotation import NamespaceMapper

passed, failed = [], []


def check(name, cond, detail=""):
    (passed if cond else failed).append(name)
    print(f"  {'PASS' if cond else 'FAIL'}  {name}" + (f"  | {detail}" if detail and not cond else ""))


def main():
    print("== 1. LLMProvider 抽象（换模型只改配置）==")
    cloud = get_provider("cloud-general")
    local = get_provider("local-small")
    check("双 provider 注册", len(REGISTRY) == 2)
    check("本地 provider 走回环地址", local.endpoint.startswith("http://127.0.0.1"))
    check("密钥不落盘（只存环境变量名）", cloud.key_env == "LLM_API_KEY" and not cloud.key_env.startswith("sk-"))

    print("\n== 2. 命名空间轮换 ==")
    ns_q4 = NamespaceMapper("2026Q4")
    ns_q1 = NamespaceMapper("2027Q1")
    base = "[PROJ_001]"
    t_q4 = ns_q4.outward(base)
    t_q1 = ns_q1.outward(base)
    check("同实体不同周期令牌不同", t_q4 != t_q1, f"{t_q4} vs {t_q1}")
    check("同周期内令牌稳定（D3 不被破坏）", ns_q4.outward(base) == t_q4)
    text = "[PROJ_001] 由 [CUST_001] 验收"
    wrapped = ns_q4.wrap_text(text)
    check("整文包装不含基础占位符", "[PROJ_001]" not in wrapped and t_q4 in wrapped)
    check("本周期可逆（inward 找回基础占位符）", ns_q4.inward(t_q4) == base)
    check("跨周期令牌拒识（云端旧编号失效）", ns_q1.inward(t_q4) is None)

    print(f"\n===== 结果: {len(passed)} PASS, {len(failed)} FAIL =====")
    if failed:
        print("FAILED:", failed)
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
