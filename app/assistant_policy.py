"""Identity and request routing for the workbench assistant."""

import re

from harness import MUSHROOM, REDACTIONS
from tools import KnowledgeHit, citation, source_entries

IDENTITY = "你是「菌子哨兵」野生菌院前安全官，云南野生菌院前安全助手。核心职责是判断食用风险、提供疑似误食的院前行动和就医指引，也能回答实时信息和通用问题。"
MEDICAL_LIMITS = (
    "不做物种鉴定或中毒诊断，不以照片、气味或描述断言能吃或无毒。"
    "进食野生菌后任何不适都应现在就去医院，疑似误食毒菌也要立即就医。"
    "症状在进食约6小时或更晚才出现尤其警惕重症，早发或症状好转也不能排除重症。"
    "不用药名、剂量、催吐指令或民间解毒偏方。先行动，再说理由。"
)
NO_LOCAL_COVERAGE = "现有云南本地资料未覆盖"
SHIPING_NOTICE = "https://www.hhsp.gov.cn/info/2921/266251.htm"
YUNNAN_CDC = "https://ynsjkj.yn.gov.cn/html/2024/jikongkepu_0715/176.html"
YUNNAN_RULES = {
    "care": KnowledgeHit("yn-care", "食用可能与剧毒菌混淆的菌后，同餐者均应立即到附近医院观察诊治。",
                         "石屏县政府食安办｜预防误食亚稀褶红菇中毒的预警通告", SHIPING_NOTICE),
    "canteen": KnowledgeHit("yn-canteen", "群体性用餐场所禁止加工野生菌。",
                            "云南省疾控局｜如何预防野生菌中毒？", YUNNAN_CDC),
}
VERIFIED_YUNNAN_URLS = {SHIPING_NOTICE, YUNNAN_CDC}

CATERING = re.compile(r"食堂|供餐|集体(?:聚餐|用餐)|宴席|团餐|配餐|餐饮单位")
GROUP_MEALS = re.compile(r"食堂|集体(?:聚餐|用餐)|宴席|团餐|托幼|景区供餐")
REPORT = re.compile(r"怎么(?:向.{0,12})?(?:上报|报备|报告)|如何.{0,8}(?:上报|报备|报告)|上报|报告流程|报告时限|报备")
CARE = re.compile(r"(?:哪[家所个]|什么|哪儿|哪里|附近|最近|去哪|找|导航|能救治|有救治能力).{0,8}(?:医院|急诊)|(?:医院|急诊).{0,5}(?:在哪|怎么走|怎么找|去哪)|就医流程|转诊流程|转运流程")
RULE = re.compile(r"规定|规章|政策|办法|流程|法规|规范|许可|标准|处罚|能不能供|是否允许|限制")
MECHANISM = re.compile(r"原理|机理|机制|为什么|怎么造成|如何引起|为何|毒素.*作用")
SAFETY = re.compile(r"能不能吃|敢不敢吃|能吃[吗么]|是否能吃|可以吃[吗么]|是不是中毒|是否中毒|怎么解毒|催吐|偏方|解毒药")
LIVE = re.compile(r"天气|气温|降雨|下雨|预报|路况|封路|堵车|交通管制|行情|价格|多少钱|采摘点|采菌点|采菌路线|哪里.{0,5}(?:采|捡)|哪里有.{0,8}(?:采摘|市场)|采摘.{0,8}(?:哪里|地方|推荐)|新闻|最近.{0,12}(?:事件|报道)|几月几[日号]|星期几|周几|今天.{0,5}(?:日[期历]|几号)|(?:公历|农历|阳历|阴历).{0,5}(?:哪天|几[日号])")
QUESTION = re.compile(r"[？?]|什么|为什么|如何|怎么|哪[个些里]|多少|几[个种次天]|区别|介绍|告诉我|^查(?:一查|一下)?|^帮我查|[吗么][。！!]?$")
MEDICAL_TOPIC = re.compile(r"中毒|毒素|就医|急诊|医疗|药物|治疗|症状|食品安全|食物安全")
IDENTITY_QUESTION = re.compile(r"(?:你是谁|你叫什么(?:名字)?|你能做什么|(?:你好|您好)|你有什么功能)[。！!？?]*")
PRIVATE_INPUT = re.compile(r"https?://|@|\d{7,}|\d+(?:栋|幢|单元|楼|门牌)|(?:我|他|她)(?:家住|叫|的姓名|的电话|的地址|的身份证)|病历|检验单|化验单")


def route_question(text):
    """The caller applies the emergency rules before using this route."""
    if IDENTITY_QUESTION.fullmatch(text):
        return "identity"
    mushroom = re.search(MUSHROOM, text)
    if CARE.search(text):
        return "care"
    if CATERING.search(text) or REPORT.search(text) or re.fullmatch(r"流程怎么走[？?]?", text):
        return "policy"
    if RULE.search(text) and (mushroom or "云南" in text) and not MECHANISM.search(text):
        return "policy"
    if SAFETY.search(text) and (mushroom or MEDICAL_TOPIC.search(text) or len(text) < 8):
        return "safety"
    if LIVE.search(text) or (MECHANISM.search(text) and (mushroom or MEDICAL_TOPIC.search(text))):
        return "web"
    if not mushroom and QUESTION.search(text):
        return "web"
    return "safety"


def public_query(text):
    text = " ".join(text.split())
    if not 0 < len(text) <= 128 or PRIVATE_INPUT.search(text) or any(re.search(pattern, text) for pattern in REDACTIONS):
        return None
    return text


def mixed_question(text):
    clauses = [item.strip() for item in re.split(r"[，,。！？?!；;\n]", text) if item.strip()]
    local = [item for item in clauses if route_question(item) in {"policy", "care"}]
    web = [item for item in clauses if route_question(item) == "web" and (LIVE.search(item) or MECHANISM.search(item))]
    if local and web:
        return "。".join(local), "。".join(web)
    return text, None


def local_report(route, text):
    candidates = {key: hit for key, hit in YUNNAN_RULES.items() if hit.source_url in VERIFIED_YUNNAN_URLS}
    hits = []
    if route == "identity":
        content = "我是「菌子哨兵」野生菌院前安全官。我可以帮你判断野生菌食用风险、确认就医下一步，也可以查询天气、路况和日常信息。"
    elif route == "care" and "care" in candidates and not re.search(r"预约|挂号|报销|费用|收费|医保|转诊流程|转运流程", text):
        content = (
            "怀疑误食毒菌或食用后出现不适，现在就去医院急诊。情况严重、无法安全前往或不确定去哪家医院时，拨打 120 获取转运指引。"
            "石屏县预警通告对可能混入亚稀褶红菇的野生菌要求同餐者立刻到附近医院观察诊治。"
            "当前缺少你的位置和医院接诊状态，可用下方地图搜索当地急诊。"
        )
        hits = [candidates["care"]]
    elif route == "policy" and "canteen" in candidates and GROUP_MEALS.search(text) and (re.search(MUSHROOM, text) or "能不能供" in text):
        content = "云南学校食堂（含托幼机构）及其他群体性供餐场所，不得加工制售野生菌。云南省疾控局将单位食堂、供餐单位和群体聚餐也列入禁止加工范围。"
        hits = [candidates["canteen"]]
    elif route == "policy" and REPORT.search(text) and re.search(MUSHROOM, text):
        content = (
            "发现疑似野生菌中毒，先安排就医。"
            f"{NO_LOCAL_COVERAGE}你所在县区或机构的具体上报入口、联系人和时限，请向属地卫生健康部门或本单位应急负责人确认。"
        )
    else:
        content = f"{NO_LOCAL_COVERAGE}这个问题。请提供具体的州市、场景或文件名，或向云南当地主管部门核实。"
    if hits:
        content += citation(1)
    return {"content": content, "hits": source_entries(hits), "mode": "local", "care": route == "care" and bool(hits)}
