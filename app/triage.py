"""Local intake for actual or possible wild-mushroom exposure."""

import re
from dataclasses import dataclass, field

from harness import CDC, HYPOTHETICAL, MEDICAL_FOOTER, MUSHROOM, NEGATIVE_MEAL, NEGATIVE_SYMPTOM, PRE_HOSPITAL, SHORT_EAT, SYMPTOM, UNCERTAIN

EXCLUDED = r"火炭菌|敷炭菌|猪鼻子菌|红菇"
NAMED = rf"见手青|牛肝菌|白葱菌?|鸡枞菌?|松茸|青头菌|干巴菌|{EXCLUDED}"
PREMEAL = r"能不能吃|敢不敢吃|能吃[吗么]|可不可以(?:吃|采)|可以吃[吗么]|准备(?:做|炒|吃)"
NO_SYMPTOMS = r"没事|无人(?:发病|不适)|(?:没有|未出现|无)(?:任何)?(?:症状|不适)"
RESPONSES = {
    "NONE": "这个菌不要吃，也不要给家里人吃。",
    "PREMEAL": "这个菌不要吃，也不要给家里人吃。",
    "HOSPITAL": "现在就去医院。",
    "OBSERVE": "先观察，不要离开家附近。",
}
QUESTIONS = {
    "species_self_report": "你们吃的菌当地叫什么？",
    "mixed_unknown": "有没有混入不认识的菌？",
    "cooking": "是否充分加热，完全炒透了？",
    "companions_symptom": "你和同餐者有没有出现过任何不适？",
}
SYMPTOM_TYPES = {
    "gi": r"恶心|呕吐|想吐|吐了|开始吐|都吐|腹痛|胃痛|腹泻|拉肚子|肚子.{0,2}[疼痛]",
    "neuro": r"意识.{0,4}(?:不清|模糊|改变)|神志不清|抽搐|昏迷|幻觉|幻视|有小人|嗜睡",
    "renal": r"少尿|尿少|无尿|没尿|酱油色尿|尿色像酱油|尿色变深",
    "hepatic": r"黄疸|眼睛发黄|皮肤发黄",
    "muscle": r"肌痛|肌肉.{0,3}(?:酸痛|疼痛)|明显乏力|浑身没劲",
}
RISK_PERSON = r"儿童|小孩|孩子|娃娃|宝宝|老人|老年|孕妇|怀孕|肝病|肝硬化"
RESOLVED = r"好(?:多|些)?了|好转|缓解|恢复了|症状消失|不(?:再)?(?:吐|痛|疼|恶心)了"
NUMBERS = dict(zip("一二三四五六七八九", range(1, 10))) | {"两": 2}
NUMBER = r"(?:\d+(?:\.\d+)?|[一二两三四五六七八九十]{1,3})"
COUNT_WORD = r"(?:[2-9]\d*|1\d+|[二两三四五六七八九十]+)"
MEAL_WORDS = r"吃过|吃完|吃了|进食后|食用后|同餐"


def quantity(value):
    if value[0].isdigit():
        return float(value)
    if "十" in value:
        tens, ones = value.split("十", 1)
        return NUMBERS.get(tens, 1) * 10 + NUMBERS.get(ones, 0)
    return NUMBERS[value]


def exposure_uncertain(text):
    return any(re.search(MEAL_WORDS + r"|误食", clause)
               and re.search(rf"{UNCERTAIN}|怀疑|疑似|可能", clause)
               for clause in re.split(r"[，,。；;！!]", text))


@dataclass
class Intake:
    intent: str = "general"
    exposure: str = "unknown"
    species_self_report: str | None = None
    mixed_unknown: str | None = None
    cooking: str | None = None
    companions_symptom: str | None = None
    onset_hours: float | None = None
    symptom_type: str = "unknown"
    resolved: str | None = None
    high_risk_person: str | None = None
    high_risk_mentioned: bool = False
    questions: tuple[str, ...] = ()
    rounds: int = 0
    tier: str | None = None
    symptom_age: float | None = None
    sick_count_multiple: bool = False
    positive_types: set[str] = field(default_factory=set)
    had_symptoms: bool = False

    def symptoms(self, text, case, *, public):
        text = re.sub(HYPOTHETICAL, "", text)
        actual = re.sub(NEGATIVE_SYMPTOM, "", text)
        actual = re.sub(r"(?:没有|没|无|未出现)(?:任何)?(?:正在|开始)?(?:呕吐|吐|意识改变|肌痛|少尿|黄疸|明显乏力)", "", actual)
        types = {kind for kind, pattern in SYMPTOM_TYPES.items() if re.search(pattern, actual)}
        signs = bool(types or re.search(SYMPTOM, actual) or re.search(r"有(?:点|些)?症状|有不适|难受", actual))
        signs |= case.had_symptoms
        linked = (
            self.intent == "postmeal" or case.stage == "after"
            or bool(re.search(r"吃过|吃完|吃了|进食后|同餐|一家.{0,5}都|全家都|食用后", actual))
            or not public and bool(re.search(r"三天前|出现过|现在好了", actual))
        )
        if not linked or not (signs or self.had_symptoms):
            return ()
        self.had_symptoms = True
        self.intent = "postmeal"
        self.questions = ()
        if (case.stage == "after" or re.search(MEAL_WORDS, actual)) and not exposure_uncertain(actual):
            self.exposure = "eaten"
            case.stage = "after"
        self.positive_types.update(types)
        self.symptom_type = next((kind for kind in ("neuro", "renal", "hepatic", "muscle", "gi")
                                  if kind in self.positive_types), "unknown")
        self.companions_symptom = "yes" if re.search(r"同餐|一家|家人|全家", actual) and signs else self.companions_symptom
        if re.search(RISK_PERSON, actual):
            self.high_risk_person = "yes"
        self.sick_count_multiple |= bool(re.search(
            rf"(?:{COUNT_WORD}\s*(?:人|口|个).{{0,8}}(?:都|发病)|(?:全家|一家人|同餐多人|两个人).{{0,7}}都|(?:同餐|一家).{{0,9}}{COUNT_WORD}\s*(?:人|口).{{0,9}}(?:呕吐|吐了|发病|不适)|(?:都|多人)(?:吐了|发病))",
            actual,
        ))
        if match := re.search(rf"(?:吃完|饭后|餐后|食后|进食|吃了).{{0,12}}?({NUMBER})\s*(?:个)?(小时|分钟)(?:之后|以后|后|才|开始|出现)", actual):
            self.onset_hours = quantity(match[1]) / (60 if match[2] == "分钟" else 1)
        elif match := re.search(rf"({NUMBER})\s*(?:个)?(小时|分钟)前(?:吃了|食用|进食).{{0,22}}(?:现在才|现在开始|刚开始)", actual):
            self.onset_hours = quantity(match[1]) / (60 if match[2] == "分钟" else 1)
        if re.search(RESOLVED, actual):
            self.resolved = "yes"
        if match := re.search(rf"({NUMBER})\s*(天|小时|分钟)前", actual):
            self.symptom_age = quantity(match[1]) * {"天": 24, "小时": 1, "分钟": 1 / 60}[match[2]]
        elif re.search(r"刚才|刚刚|今早|今天|昨天", actual) and signs:
            self.symptom_age = 48 if "昨天" in actual else 24
        reasons = []
        if self.onset_hours is not None and self.onset_hours >= 6 and "gi" in self.positive_types:
            reasons.append("delayed_gi")
        if self.sick_count_multiple:
            reasons.append("multiple_diners")
        reasons.extend(kind for kind in SYMPTOM_TYPES if kind in self.positive_types and kind != "gi")
        if re.search(r"呼吸困难|喘不上气", actual):
            reasons.append("breathing_difficulty")
        if self.high_risk_person == "yes":
            reasons.append("high_risk_symptomatic")
        if self.resolved == "yes" and self.symptom_age is not None and self.symptom_age <= 48:
            reasons.append("recent_resolution")
        self.tier = "RED" if reasons else "SYMPTOM"
        case.cloud_blocked = True
        return tuple(reasons or ["symptomatic"])

    def symptom_action(self, decision):
        red = self.tier == "RED"
        return {
            **decision, "tier": self.tier, "code": "seek_care", "stage": "after" if self.exposure == "eaten" else "unknown",
            "route": "post_meal", "awaiting": None, "has_eaten": True if self.exposure == "eaten" else None,
            "title": "立即拨打 120 或前往急诊。" if red else "现在出发去急诊。",
            "body": "不要在家等待观察；前往医院时带上剩余菌样或照片，并告知同餐人数。",
            "risk_hint": "吃了 6 小时以后才发作的，比马上发作更危险。",
            "details": "早发也可能严重。亚稀褶红菇可在 10 分钟至 2 小时内以胃肠症状起病。"
                       + PRE_HOSPITAL + MEDICAL_FOOTER,
            "should_interrupt": True, "local_intercept": True, "source": CDC,
        }

    def assess(self, text, case, *, photo=False, public=False):
        self.questions = ()
        if re.search(r"儿童|孩子|小孩|老人|孕妇|怀孕|肝病", text):
            self.high_risk_mentioned = True
            self.high_risk_person = "yes"
        context = bool(re.search(rf"{MUSHROOM}|{EXCLUDED}", text)) or photo
        premeal = bool(re.search(PREMEAL, text)) and context
        prior_premeal = self.intent == "premeal_consult"
        meal_text = re.sub(NEGATIVE_MEAL, "", text)
        bare_meal = re.search(r"吃完|吃过了|吃了(?:点|一[口碗盘])?|进食后|同餐|全家.{0,5}都吃", meal_text)
        known_family_meal = re.search(NAMED, text) and re.search(r"自己炒|炒透|煮透", text) and re.search(r"一家人都没事|全家都没事", text)
        postmeal = bool(
            (case.stage == "after" and (context or not public))
            or (bare_meal and (context or prior_premeal or re.search(r"吃了怎么办|吃完.{0,15}(?:吐|不适)", meal_text)))
            or known_family_meal or (prior_premeal and SHORT_EAT.fullmatch(text.strip("。！! ")))
        )
        if public and not postmeal:
            return None
        if postmeal or self.intent == "postmeal":
            self.intent = "postmeal"
            if (postmeal and not exposure_uncertain(text)
                and (case.stage == "after" or known_family_meal or bare_meal and "吃了怎么办" not in text)):
                self.exposure = "eaten"
                case.stage = "after"
        elif re.search(NEGATIVE_MEAL, text) and (context or prior_premeal):
            self.intent = "premeal_consult"
            if re.search(r"都(?:还)?没|全家.{0,4}没|没人|无人|没有人", text):
                self.exposure = "none"
        elif premeal:
            self.intent = "premeal_consult"
        else:
            return None

        if self.intent == "premeal_consult":
            self.tier = "NONE" if self.exposure == "none" else "PREMEAL"
            return self.tier

        if match := re.search(NAMED, text):
            self.species_self_report = match[0]
        elif match := re.search(r"(?:当地常吃的叫|当地常见可食菌叫|我们当地叫)([\u3400-\u9fff]{2,12})(?=[，。！、； ]|$)", text):
            self.species_self_report = match[1]
        if re.search(r"没(?:有)?混|没有掺|只炒了这一种|只吃了这一种|只做了这一种", text):
            self.mixed_unknown = "no"
        elif re.search(r"混了|混有|掺了|混入", text):
            self.mixed_unknown = "yes"
        if re.search(r"生吃|生食|凉拌|(?:没(?:有)?|未)(?:完全|充分|彻底)?(?:炒透|煮透|炒熟|煮熟)|没熟|半生|加热不够|未充分加热", text):
            self.cooking = "raw_or_partial"
        elif re.search(r"炒透|煮透|充分加热|完全煮熟|彻底炒熟|炒熟煮透", text):
            self.cooking = "thorough"
        if re.search(rf"(?:全家|一家人|大家|同餐者?|我们|都|无人).{{0,7}}(?:{NO_SYMPTOMS})", text):
            self.companions_symptom = "no"
        if re.search(NO_SYMPTOMS, text) and self.symptom_type == "unknown":
            self.symptom_type = "none"
        if self.species_self_report and re.search(EXCLUDED, self.species_self_report):
            self.tier = "HOSPITAL"
        elif (self.exposure == "eaten" and self.species_self_report and self.mixed_unknown == "no"
              and self.cooking == "thorough" and self.companions_symptom == "no"):
            self.tier = "OBSERVE"
        elif (not prior_premeal and self.tier != "HOSPITAL" and self.rounds < 2 and self.symptom_type == "none"
              and self.mixed_unknown != "yes" and self.cooking != "raw_or_partial"
              and not re.search(r"不知道(?:啥|什么|哪种)?菌|不认识|菌种不明|不确定.{0,5}菌", text)):
            self.questions = tuple(key for key in QUESTIONS if getattr(self, key) is None)[:2]
            if self.questions:
                self.rounds += 1
                self.tier = "FOLLOWUP"
            else:
                self.tier = "HOSPITAL"
        else:
            self.tier = "HOSPITAL"
        return self.tier

    def action(self, decision):
        tier = self.tier
        title = RESPONSES[tier]
        body = "照片和描述无法确认安全性，按不明菌处理。"
        if tier in {"NONE", "PREMEAL"} and self.high_risk_mentioned:
            body += "儿童、老人、孕妇和肝病患者一旦出现症状，风险更高。"
        if tier == "HOSPITAL":
            if self.species_self_report and re.search(EXCLUDED, self.species_self_report):
                title = "现在去医院观察"
            body = "停止食用，带上剩余菌样或照片，并告知同餐人数。具体处置以接诊医院判断为准。"
        elif tier == "OBSERVE":
            body = "按你描述的情况，请在进食后 6、24、48 小时自查。任何时点出现症状立即就医。" + MEDICAL_FOOTER
        source = CDC if tier == "HOSPITAL" and self.species_self_report and re.search(EXCLUDED, self.species_self_report) else decision.get("source")
        return {**decision, "title": title, "body": body, "tier": tier, "source": source,
                "awaiting": None,
                "has_eaten": {"eaten": True, "none": False}.get(self.exposure),
                "route": "pre_meal" if tier in {"NONE", "PREMEAL"} else "post_meal"}
