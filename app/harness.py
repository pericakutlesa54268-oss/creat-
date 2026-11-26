import re
from dataclasses import dataclass, field

from visit_store import VISIT_FIELDS, VisitFields
from tools import WARNING_URL

NOTICE = WARNING_URL
CDC = "https://www.hhsp.gov.cn/info/2921/266251.htm"
DELAYED_ONSET = "进食约 6 小时或更晚才出现症状，尤其要警惕严重中毒。早发也不能排除重症。"
PRE_HOSPITAL = "停止食用。避免催吐、擅自用药和所谓解毒偏方。条件允许时带上剩余食物或照片，告诉医生进食和发病时间。"
MEDICAL_FOOTER = "具体处置以接诊医院判断为准。"

MUSHROOM = r"野生菌|菌子|野蘑菇|蘑菇|见手青|牛肝菌|白葱菌?|鸡枞菌?|松茸|青头菌|干巴菌|鹅膏|毒菌|菌汤|菌菇|这(?:种|些|个|批)?菌|菌(?=后|以后|之后|了|，|。|$)"
SYMPTOM = (
    r"意识不清|意识模糊|呼吸困难|抽搐|昏迷|肚子绞[疼痛]|肚子疼|肚子痛|肚子不舒服|"
    r"脑壳(?:也|有点|有些)?晕(?:乎乎)?|(?:眼睛前面|眼前)有小人(?:在)?飘|不舒服|不适|"
    r"胃痛|腹痛|头晕|头痛|恶心|呕吐|想吐|吐了|拉肚子|腹泻|幻觉|疼痛|"
    r"黄疸|眼睛发黄|皮肤发黄|尿色变深|尿少|无尿|胸闷|胸痛|心悸|心慌|发热|发烧|"
    r"寒战|乏力|浑身没劲|视物模糊|看不清|手脚(?:发麻|麻木)|嗜睡|皮疹|红肿"
)
NEGATIVE_SYMPTOM = rf"(?:从未|没有|没|尚未|未|无)(?:再|出现过?|觉得|任何|有过|有|了|\s){{0,3}}(?:{SYMPTOM}|症状)"
UNCERTAIN = r"不确定|不知道|记不清|说不准|尚不清楚|暂不清楚|不清楚|是否|有没有"
NEGATION = r"(?:还没|没有|尚未|没敢|并未|未曾|没|未)(?:有)?"
NEGATIVE_MEAL = rf"{NEGATION}(?:(?:吃|尝|喝|食用|进食|服用)(?:完|了|过|下)?|整(?:过|了)?(?=(?:一|两|几)(?:盘|碗|份|口)(?:{MUSHROOM})))"
NEGATIVE_EAT = rf"{NEGATIVE_MEAL}|{NEGATION}误食"
EAT = r"吃|食用|进食|喝|误食|尝|服用"
PRE_MEAL_QUESTION = r"(?:能不能|可不可以|能|可以|敢不敢)(?:吃|食用|进食)(?:[^，。！？!?；;\n]{0,12})?(?:吗|么|[？?])"
MEAL = re.compile(
    rf"(?:{EAT})\s*[^，。！？；,!?;\n]{{0,22}}?(?:{MUSHROOM})|"
    rf"(?:{MUSHROOM})[^，。！？；,!?;\n]{{0,12}}?(?:吃过|吃了|食用过|食用了)"
)
COLLOQUIAL_MEAL = re.compile(rf"整(?:了|过)(?:一|两|几)(?:盘|碗|份|口)(?:{MUSHROOM})")
SHARED_MEAL = re.compile(
    rf"(?:{MUSHROOM})[^，,。！？!?；;\n]{{0,12}}[，,][^，,。！？!?；;\n]{{0,14}}?"
    r"(?:全家|一家人|大家|我们)都?吃(?:了|过)(?=[，,。！？!?；;\n]|$)"
)
HYPOTHETICAL = r"(?:如果|假如|假设|万一|要是)[^，。！？?!；;]*"
TOXIN = r"(?:误食|吃了|吃到|吃下|食用).{0,8}(?:有毒|毒菌|毒蘑菇|鹅膏)|(?:疑似|怀疑|可能).{0,12}(?:中毒|误食|毒菌|毒蘑菇)|误食"
CARD_REQUEST = r"就诊卡|就诊信息|就医卡"
DEMO_MARKER = re.compile(r"模拟(?:案例|用例|演示)|【模拟】")
SHORT_EAT = re.compile(r"(?:(?:我|他|她|我们|大家)(?:都)?\s*)?(?:(?:已经|早就|刚(?:刚)?|确实)\s*)?(?:吃(?:过了?|完了?|了)|食用(?:过了?|了))(?:呀|啊|呢|的)?")
SHORT_NO = re.compile(r"(?:没有|没|没有呢|还没|尚未|没有了)")
SHORT_SYMPTOM_YES = re.compile(r"(?:有|有了|有过|有的|有一点|有点|有啊|有呢)")
CORRECTION = re.compile(rf"^({'|'.join(VISIT_FIELDS.values())})\s*[:：]\s*(.*)$")
UNSAFE_STATEMENTS = {
    "seek_care": ("立即就医", f"现在就去医院急诊。某些野生菌中毒会出现「假愈期」，症状暂时缓解也不能耽搁就医。{DELAYED_ONSET}{PRE_HOSPITAL}{MEDICAL_FOOTER}"),
    "urgent_help": ("立即拨打 120 或就医", f"怀疑误食有毒野生菌，请立即就医。意识异常、呼吸困难或无法安全前往时，请立即拨打 120。{DELAYED_ONSET}{PRE_HOSPITAL}{MEDICAL_FOOTER}"),
    "possible_risk": ("先确认是否食用和出现不适", "如果已食用野生菌并出现不适，请立即就医。怀疑误食有毒野生菌时，请立即联系急救或就医。"),
    "clarify": ("先确认食用情况", "请说明有没有吃过野生菌，以及食用后有没有出现不适。"),
    "general": ("停止食用，保留剩样", "如出现过不适，请立即就医。怀疑误食有毒野生菌时，请立即联系急救或就医。"),
    "withhold": ("不要食用这批无法确认的野生菌", "颜色、气味、外观或卖家的叫法都无法确认食用安全。若已食用并出现不适，或怀疑误食毒菌，请立即就医。"),
}
URGENT = {"seek_care", "urgent_help"}
POST_MEAL_QUESTION = (
    "确认餐后症状",
    "吃完后有没有头晕、恶心、肚子疼等不适？如果已出现不适，请立即就医。",
)
DEMO_INPUT = {
    "after": "我二舅昨天送来的见手青，晌午炒了一盘全家吃了，现在我妈说恶心想吐，还说眼睛前面有小人飘。",
    "before": "今早去农贸市场，那个卖菜的大妈说这叫白葱，我买了两斤，但是这个伞伞上面有点红红的，敢不敢吃啊？",
    "dialect": "咋个整啊，刚刚整了一盘菌子，现在肚子绞疼呢，脑壳也晕乎乎呢，咋个整嘛！",
}
DEMO_FIELDS = {
    "eatenAt": "晌午", "food": "二舅送来的见手青，炒了一盘", "people": "全家同餐，妈妈报告不适",
}


@dataclass
class Case:
    stage: str = "unknown"
    symptoms: str = "unknown"
    had_symptoms: bool = False
    suspected_poison: bool = False
    cloud_blocked: bool = False
    demo: bool = False
    facts: dict = field(default_factory=dict)
    awaiting: str | None = None

    def action(self, possible=False):
        code = "clarify"
        if self.had_symptoms:
            code = "seek_care"
        elif self.suspected_poison:
            code = "urgent_help"
        elif possible or (self.stage == "after" and self.symptoms == "unknown"):
            code = "possible_risk"
        elif self.stage == "after":
            code = "general"
        elif self.stage == "before":
            code = "withhold"
        self.awaiting = None
        if code == "possible_risk" and self.stage == "after":
            self.awaiting = "symptoms"
        elif code in {"clarify", "possible_risk"}:
            self.awaiting = "consumption"
        title, body = POST_MEAL_QUESTION if self.awaiting == "symptoms" else UNSAFE_STATEMENTS[code]
        self.cloud_blocked |= code in URGENT
        return {
            "code": code, "title": title, "body": body, "should_interrupt": code in URGENT,
            "source": CDC if code in URGENT else NOTICE, "stage": self.stage,
            "is_demo": self.demo, "awaiting": self.awaiting,
            "route": "post_meal" if self.stage == "after" else "pre_meal" if self.stage == "before" else "clarify",
            "has_eaten": self.stage == "after" if self.stage != "unknown" else None,
        }

    def local_check(self, text):
        self.demo |= bool(DEMO_MARKER.search(text))
        edit = CORRECTION.fullmatch(text)
        if edit:
            key = next(key for key, label in VISIT_FIELDS.items() if label == edit[1])
            self.facts[key] = edit[2].strip()[:200]
        unmarked = re.sub(r"^(?:【模拟】|模拟(?:案例|用例|演示))\s*[:：]?\s*", "", text)
        actual = re.sub(HYPOTHETICAL, "", unmarked)
        replies = [clause.strip() for clause in re.split(r"[，,。！!；;\n]", actual)]
        confirms_meal = self.awaiting == "consumption" and any(SHORT_EAT.fullmatch(reply) for reply in replies)
        short_no = len([reply for reply in replies if reply]) == 1 and any(SHORT_NO.fullmatch(reply) for reply in replies)
        without_negative_eating = re.sub(PRE_MEAL_QUESTION, "", re.sub(NEGATIVE_EAT, "", actual))
        meal = MEAL.search(without_negative_eating)
        before = bool(re.search(rf"{NEGATIVE_MEAL}|{PRE_MEAL_QUESTION}|还没下锅|餐前", actual)) or (
            self.awaiting == "consumption" and short_no
        )
        positive_text = "，".join(
            re.sub(NEGATIVE_SYMPTOM, "", clause)
            for clause in re.split(r"[，。！？!?；;\n]", actual)
            if not re.search(UNCERTAIN, clause)
        )
        signs = list(dict.fromkeys(re.findall(SYMPTOM, positive_text)))
        suspect = any(
            re.search(TOXIN, clause) and not re.search(r"没(?:有)?误食|未误食|排除|没(?:有)?中毒", clause)
            for clause in re.split(r"[，。！？!?；;\n]", without_negative_eating)
        )
        explicit_after = suspect or any(
            (MEAL.search(clause) or (not before and COLLOQUIAL_MEAL.search(clause)))
            and not re.search(UNCERTAIN, clause)
            for clause in re.split(r"[，。！？!?；;\n]", without_negative_eating)
        )
        if not before and (shared_meal := SHARED_MEAL.search(without_negative_eating)):
            explicit_after |= not re.search(UNCERTAIN, shared_meal[0])
        if explicit_after or (confirms_meal and not before):
            self.stage = "after"
        elif self.stage != "after" and before:
            self.stage = "before"
        if self.stage == "after":
            if signs or (self.awaiting == "symptoms" and any(SHORT_SYMPTOM_YES.fullmatch(reply) for reply in replies)):
                self.had_symptoms = True
                self.symptoms = "yes"
                if signs and not edit and (not self.facts.get("symptomText") or any(s not in {"不适", "不舒服"} for s in signs)):
                    self.facts["symptomText"] = "、".join(signs)[:200]
            elif re.search(NEGATIVE_SYMPTOM, actual) or (self.awaiting == "symptoms" and short_no):
                self.symptoms = "no"
            self.suspected_poison |= suspect
        possible = bool(
            (re.search(SYMPTOM, re.sub(NEGATIVE_SYMPTOM, "", actual)) and self.stage != "before")
            or (meal and re.search(UNCERTAIN, actual))
        )
        return self.action(possible), bool(edit), bool(re.search(CARD_REQUEST, text))

    def apply_facts(self, result, shared_text):
        if self.stage != "after" and result.stage != "unknown":
            self.stage = result.stage
        if self.stage == "after":
            if result.symptoms != "unknown":
                self.symptoms = result.symptoms
            self.had_symptoms |= result.symptoms == "yes"
            self.suspected_poison |= result.suspected_poison
        for key, value in result.visit_fields.model_dump(exclude_none=True).items():
            if value and value in shared_text and value != shared_text and "【已遮蔽】" not in value and not self.facts.get(key):
                self.facts[key] = value
        return self.action()

    def draft(self):
        return VisitFields(**{key: self.facts.get(key, "") for key in VISIT_FIELDS})


# 只允许固定词汇和明确时间格式出机。遮蔽后仍有未识别文字时整轮留在本机。
REDACTIONS = (
    r"(?<!\d)1[3-9]\d{9}(?!\d)",
    r"(?<!\d)(?:\d{17}[\dXx]|\d{15})(?!\d)",
    r"(?:姓名|名字|联系人|身份证号?|证件号|手机号|电话|详细地址|家庭住址|住址|地址)\s*[:：]\s*[^，。！？；,\n]+",
    r"(?:我叫|他叫|她叫|患者叫)[\u3400-\u9fff]{2,8}(?=[，。！？；,\n])",
)
SAFE_WORDS = (
    r"[\s，。！？、；,.!?：:（）()]+|【已遮蔽】|"
    r"(?:[01]?\d|2[0-3])[:：][0-5]\d|[一二三四五六七八九十两\d]{1,3}(?:点半?|时|分钟|小时|人|份|片|口)|"
    rf"{MUSHROOM}|{SYMPTOM}|{UNCERTAIN}|"
    r"这批|这份|品种|来源|市集|市场|买来|采摘|自己|家里|朋友|炒过|炒的|煮过|煮的|刚才|今天|昨天|前天|"
    r"晌午|上午|中午|下午|早上|晚上|清晨|饭后|餐后|饭前|餐前|午饭|晚饭|早餐|"
    r"没有|还没|还留|现在|后来|之前|已经|一点|好转|好了|发生|出现过|出现|症状|进食|食用|"
    r"吃过|吃了|吃完|吃下|误食|想先|想|知道|了解|确认|判断|风险|问题|能不能|可不可以|可以|"
    r"剩样|样品|同餐|一起|还有|留有|只有|就诊卡|就诊信息|整理|生成|[我他她们和的是否有没无曾才刚于在过了都就要能吃喝想买请吗呢也和]"
)
SAFE_TOKEN = re.compile(SAFE_WORDS)


def cloud_text_or_none(text):
    filtered = text
    for pattern in REDACTIONS:
        filtered = re.sub(pattern, "【已遮蔽】", filtered)
    if SAFE_TOKEN.sub("", filtered):
        return None
    if not re.search(MUSHROOM, filtered):
        return None
    return filtered
