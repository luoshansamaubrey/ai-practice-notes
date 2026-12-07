"""补偿注入器：拼装出域 prompt = preamble（数据说明+写作要求+画像卡）+ 脱敏正文。

对应设计：补偿机制模式一（画像模式）；画像每条属性已过降维阶梯，与正文同走一道闸门。
"""
from profiler import Profiler

PREAMBLE = """【数据说明】文中方括号标记（如 [PROJ_001]）为脱敏占位符，对应实体画像如下。
写作要求：
- 把占位符当作具有画像属性的实体来写，不要猜测或编造真实名称/数值
- 可以使用画像中的类型、量级、关系、状态信息
- 涉及比较时只使用给出的相对关系（占比/排名/趋势）
实体画像：
{profiles}
【正文】
"""


class Compensator:
    def __init__(self, factbase):
        self.profiler = Profiler(factbase)

    def wrap(self, masked_text: str, grain: str = "L3") -> str:
        """脱敏文本 → 可直接发云的完整 prompt。grain 记录本卡最高降维等级。"""
        profiles = self.profiler.profile_cards(masked_text)
        return PREAMBLE.format(profiles=profiles or "- （本段无登记实体）") + masked_text
