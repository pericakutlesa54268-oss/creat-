"""Local skill registry and offline Chroma knowledge base."""
import argparse
import hashlib
import json
import math
import os
import re
import unicodedata
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Callable
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

COLLECTION = "mushroom_guidance_ngram_v1"
DEFAULT_DESTINATION = (102.707326, 25.032513, "云南省第一人民医院急诊")
WARNING_URL = "https://www.ynjc.gov.cn/jcqzfxxgk/tzgg4403/20260518/1662848.html"
COOKING_URL = "https://app.www.gov.cn/govdata/gov/201804/23/423188/article.html"
REMISSION_URL = "https://scjg.xuchang.gov.cn/zwgk/002021/20260330/33f72103-4893-4f1b-a82d-0dc4fe21d962.html"
TOXIC_SPECIES_URL = "https://www.longyang.gov.cn/info/14345/14132819.htm"
BOLETE_URL = "https://www.yncdc.cn/jkzt/jkzs/2025/15240.shtml"
CDC_2025_URL = "https://weekly.chinacdc.cn/ys/article/doi/10.46234/ccdcw2026.120"
GUIZHOU_AMANITA_URL = "https://www.gzscdc.org.cn/ggfw/jkjy/rdzt/content_9246"
KB_LIMIT = 5
AMANITA_COMPARISON_ID = "guizhou-amanita-comparison"
AMANITA_COMPARISON = (
    "- **致命鹅膏**（*Amanita exitialis*）的菌盖常呈白色。\n"
    "- **灰花纹鹅膏**（*Amanita fuliginea*）的菌盖常呈灰褐至深灰褐。\n\n"
    "两者都要结合菌环和菌托比对。照片中的光线和角度会影响这些特征的判断。"
)
AMANITA_NAMES = ("致命鹅膏", "灰花纹鹅膏")
VISION_PASSAGE_IDS = (
    "unknown-mushrooms", "symptoms-after-meal", "false-remission", "cdc-detection-study",
)


@dataclass(frozen=True)
class KnowledgeHit:
    id: str
    text: str
    title: str
    source_url: str
    source_kind: str = "professional"


def canonical_source_url(url):
    if not isinstance(url, str) or re.search(r"[\s\\\x00-\x1f\x7f]", url):
        return None
    try:
        parts = urlsplit(url)
        host = parts.hostname or ""
        if (parts.scheme != "https" or parts.username or parts.password or parts.port not in (None, 443)
            or not re.fullmatch(r"(?:[a-z0-9](?:[a-z0-9-]*[a-z0-9])?\.)+[a-z]{2,63}", host)
            or host.endswith((".localhost", ".local", ".test", ".invalid"))):
            return None
    except ValueError:
        return None
    query = sorted((key, value) for key, value in parse_qsl(parts.query, keep_blank_values=True)
                   if not key.casefold().startswith("utm_") and key.casefold() not in {"gclid", "fbclid"})
    return urlunsplit(("https", host, parts.path.rstrip("/") or "/", urlencode(query), ""))


def source_entries(hits):
    by_url = {}
    for hit in hits:
        url = canonical_source_url(hit.source_url)
        if not url:
            continue
        if url not in by_url:
            if len(by_url) == KB_LIMIT:
                continue
            by_url[url] = {"number": len(by_url) + 1, "title": hit.title, "source_url": url,
                           "source_kind": hit.source_kind, "excerpt": ""}
        item = by_url[url]
        if hit.text not in item["excerpt"].splitlines():
            item["excerpt"] = "\n".join(filter(None, (item["excerpt"], hit.text)))
    return list(by_url.values())


def citation(number):
    return f" [[{number}]](#source-{number})"


def supported_amanita_comparison(text, hits):
    if all(name in text for name in AMANITA_NAMES):
        return next((hit for hit in hits if hit.id == AMANITA_COMPARISON_ID and hit.source_url == GUIZHOU_AMANITA_URL
                     and all(name in hit.text for name in AMANITA_NAMES)), None)
    return None


def text_knowledge_report(text, hits):
    sources = source_entries(hits)
    numbers = {source["source_url"]: source["number"] for source in sources}
    comparison = supported_amanita_comparison(text, hits)
    content = []
    if comparison and comparison.source_url in numbers:
        content.append("## 形态对照\n\n" + AMANITA_COMPARISON + citation(numbers[comparison.source_url]))
    elif re.search(r"区别|区分|差异|对比|相似|混淆", text):
        content.append("当前资料不足以核实两种毒菌的形态差异。比对时需结合菌盖下方、菌环、菌托及清晰的菌柄基部。")
    excerpts = [f"- {source['excerpt'].replace(chr(10), ' ')}" + citation(source["number"]) for source in sources]
    content.append("## 知识库要点\n\n" + "\n".join(excerpts))
    return {"content": "\n\n".join(content), "hits": sources}


def read_passage(item_id, text, meta):
    if not isinstance(meta, dict) or not isinstance(text, str) or not text.strip():
        return None
    url = canonical_source_url(meta.get("source_url"))
    title = meta.get("title")
    if url and isinstance(title, str) and title.strip():
        kind = "encyclopedia" if urlsplit(url).hostname.endswith(".wikipedia.org") else "professional"
        return KnowledgeHit(item_id, text, title, url, kind)
    return None


# Paraphrased public guidance, with one self-contained passage per entry.
SEED_PASSAGES = (
    KnowledgeHit(
        "unknown-mushrooms",
        "不采、不买、不吃不熟悉或难以辨认的野生菌。拿不准这批野生菌能不能吃时，请停止食用。",
        "云南省卫生健康委员会｜预防野生菌中毒预警通告（江川区政府转载）", WARNING_URL,
    ),
    KnowledgeHit(
        "cook-thoroughly",
        "只有确认可食的野生菌才宜加工，烹饪时应彻底炒熟煮透。品种不明的野生菌不要食用。",
        "中国政府网｜云南食药监局野生菌食品安全提示", COOKING_URL,
    ),
    KnowledgeHit(
        "symptoms-after-meal",
        "食用野生菌后出现头晕、恶心、呕吐、腹痛、腹泻或幻觉等不适，应立即就医并告知进食情况。",
        "云南省卫生健康委员会｜预防野生菌中毒预警通告（江川区政府转载）", WARNING_URL,
    ),
    KnowledgeHit(
        "false-remission",
        "某些毒菌中毒会出现假愈期，早期症状可能暂时缓解，之后仍可能恶化。食用野生菌后曾出现不适，即使好转也应立即就医。",
        "许昌市市场监督管理局｜野生菌中毒防控与假愈期提示", REMISSION_URL,
    ),
    KnowledgeHit(
        "amanita-lookalikes",
        "云南省疾控中心专家提醒，致命鹅膏和灰花纹鹅膏等剧毒鹅膏可造成严重肝损伤。外观相似的野生菌能不能吃，不能凭照片确定。",
        "隆阳区人民政府｜野生菌安全食用提示", TOXIC_SPECIES_URL,
    ),
    KnowledgeHit(
        "russula-lookalikes",
        "亚稀褶红菇外观与部分可食用红菇相似。单凭颜色或照片难以区分，疑似时应避免采食。",
        "隆阳区人民政府｜野生菌安全食用提示", TOXIC_SPECIES_URL,
    ),
    KnowledgeHit(
        "bolete-lookalikes",
        "见手青是一类牛肝菌的俗称。组织受伤后颜色变化可以记录，但不能以变色单独判断野生菌能不能吃。",
        "云南省疾控中心｜认识见手青", BOLETE_URL,
    ),
    KnowledgeHit(
        "clinical-species-names",
        "致命鹅膏（Amanita exitialis）、灰花纹鹅膏（Amanita fuliginea）和亚稀褶红菇（Russula subnigricans）均见于临床共识的常见有毒蘑菇名录。",
        "中国蘑菇中毒诊治临床专家共识｜常见有毒蘑菇",
        "https://hncdc.com/upload/1/cms/content/editor/1747014469948.pdf",
    ),
    KnowledgeHit(
        "cdc-2025-outbreaks", "中国疾控中心在2025年调查了828起蘑菇中毒事件，涉及2165人和13例死亡。野生菌中毒仍是食源性风险。",
        "中国疾控中心｜2025年全国蘑菇中毒监测", CDC_2025_URL,
    ),
    KnowledgeHit(
        "cdc-2025-confirmation", "野生菌中毒调查结合菌种鉴定、毒素检测和临床表现。照片和标本供专家综合比对，单张照片上的菌盖、菌褶、菌柄不足以确认食用安全。",
        "中国疾控中心｜2025年全国蘑菇中毒监测", CDC_2025_URL,
    ),
    KnowledgeHit(
        "cdc-2024-outbreaks", "中国疾控中心2024年调查了599起蘑菇中毒事件，涉及28个省级行政区。及时确认菌种、毒素和中毒类型有助于救治。",
        "中国疾控中心｜2024年全国蘑菇中毒监测", "https://pmc.ncbi.nlm.nih.gov/articles/PMC12075492/",
    ),
    KnowledgeHit(
        "cdc-detection-study", "蘑菇中毒调查会结合形态、分子鉴定及毒素检测。照片可辅助观察菌盖、菌褶和菌柄，单凭外观无法确认菌种或安全性。",
        "中国疾控中心｜蘑菇中毒事件的检测与鉴定", "https://weekly.chinacdc.cn/en/article/doi/10.46234/ccdcw2024.270",
    ),
    KnowledgeHit(
        "yunnan-color-myth", "菌盖颜色、外形或生长环境都不能用来判断野生菌能不能吃。部分毒蘑菇颜色是灰色或白色，和食用菌外形相似。",
        "广州市南沙区市场监督管理局｜预防野生蘑菇中毒风险提示", "https://www.gzns.gov.cn/gznsscjg/gkmlpt/content/10/10306/post_10306525.html",
    ),
    KnowledgeHit(
        "yunnan-sample-and-care", "食用野生菌后出现中毒症状应立即就医。保留原照片或剩余菌样有助于专业鉴定，勿为寻找样本耽误就医。",
        "曲靖经开区｜野生菌中毒风险预警", "https://qeda.qj.gov.cn/html/2025/shipinanq_0626/16958.html",
    ),
    KnowledgeHit(
        "guizhou-amanita-comparison", "致命鹅膏（Amanita exitialis）菌盖常呈白色，灰花纹鹅膏（Amanita fuliginea）菌盖常呈灰褐至深灰褐。两者均应联合检查菌环和菌托，仅凭颜色或单张照片不能区分。",
        "贵州省疾控中心｜剧毒鹅膏形态对照", GUIZHOU_AMANITA_URL,
    ),
    KnowledgeHit(
        "amanita-genetic-identification", "致命鹅膏（Amanita exitialis）和灰花纹鹅膏（Amanita fuliginea）可纳入分子方法鉴别。专业鉴别能结合遗传标记，不能仅凭照片中的菌盖颜色确定。",
        "真菌鉴定研究｜剧毒鹅膏的分子鉴别", "https://pmc.ncbi.nlm.nih.gov/articles/PMC10867329/",
    ),
    KnowledgeHit(
        "yunnan-russula-risk", "亚稀褶红菇（Russula subnigricans）是引发野生菌中毒死亡的剧毒蘑菇之一。红菇类外观容易混淆，应由专业人员鉴定。",
        "云南省疾控中心｜亚稀褶红菇和鹅膏中毒科普", "https://www.yncdc.cn/rdzt/ysjzd/kpzs/2026/17449.shtml",
    ),
    KnowledgeHit(
        "hubei-species-effects", "灰花纹鹅膏中毒可造成急性肝损伤，可能经历假愈期。亚稀褶红菇造成的中毒可出现横纹肌溶解。怀疑误食毒菌应立即就医。",
        "湖北省卫生健康委员会｜野生蘑菇中毒风险", "https://wjw.hubei.gov.cn/bmdt/jkhb/spyy/201910/t20191030_153182.shtml",
    ),
    KnowledgeHit(
        "wiki-exitialis-taxonomy", "致命鹅膏的学名为 Amanita exitialis，归入鹅膏属。此条用于核对学名和分类。",
        "维基百科｜致命鹅膏的学名与分类", "https://en.wikipedia.org/wiki/Amanita_exitialis", "encyclopedia",
    ),
    KnowledgeHit(
        "wiki-fuliginea-taxonomy", "灰花纹鹅膏的学名为 Amanita fuliginea，归入鹅膏属。此条用于核对学名和分类。",
        "维基百科｜灰花纹鹅膏的学名与分类", "https://en.wikipedia.org/wiki/Amanita_fuliginea", "encyclopedia",
    ),
)


def character_ngrams(text: str, size: int):
    normalized = unicodedata.normalize("NFKC", text).casefold()
    word = []
    for character in normalized:
        if character.isalnum():
            word.append(character)
        else:
            yield from ("".join(word[i:i + size]) for i in range(len(word) - size + 1))
            word.clear()
    yield from ("".join(word[i:i + size]) for i in range(len(word) - size + 1))


class NgramEmbedder:
    dimension = 1024

    def embed(self, text: str) -> list[float]:
        vector = [0.0] * self.dimension
        for size in (2, 3):
            for gram in character_ngrams(text, size):
                digest = hashlib.blake2b(gram.encode("utf-8"), digest_size=8).digest()
                index = int.from_bytes(digest, "little") % self.dimension
                vector[index] += 1.0
        norm = math.sqrt(sum(value * value for value in vector))
        return [value / norm for value in vector] if norm else vector

    def accepts(self, query: str, document: str) -> bool:
        grams = set(character_ngrams(query, 2))
        return len(grams.intersection(character_ngrams(document, 2))) >= min(2, len(grams)) if grams else False


def kb_directory(directory: Path | str | None = None) -> Path:
    return Path(
        directory or os.environ.get("SENTINEL_KB_DIR") or Path(__file__).with_name("mushroom_kb")
    ).expanduser().resolve()


class MushroomKB:
    def __init__(self, directory: Path | str | None = None, embedder=None):
        self.directory = kb_directory(directory)
        self.embedder = embedder or NgramEmbedder()

    def _client(self):
        import chromadb
        from chromadb.config import Settings

        return chromadb.PersistentClient(
            path=str(self.directory), settings=Settings(anonymized_telemetry=False)
        )

    def seed(self) -> int:
        passages = [read_passage(hit.id, hit.text, asdict(hit)) for hit in SEED_PASSAGES]
        if any(hit is None for hit in passages):
            raise ValueError("知识库种子包含无效的网址或摘要。")
        with self._client() as client:
            collection = client.get_or_create_collection(
                COLLECTION, embedding_function=None, configuration={"hnsw": {"space": "cosine"}}
            )
            collection.upsert(
                ids=[hit.id for hit in passages],
                documents=[hit.text for hit in passages],
                metadatas=[{"title": hit.title, "source_url": hit.source_url, "source_kind": hit.source_kind} for hit in passages],
                embeddings=[self.embedder.embed(hit.text) for hit in passages],
            )
            return collection.count()

    def query_mushroom_kb(self, query: str) -> list[KnowledgeHit]:
        if not query.strip() or not self.directory.is_dir():
            return []
        vector = self.embedder.embed(query)
        if not any(vector):
            return []

        from chromadb.errors import NotFoundError

        with self._client() as client:
            try:
                collection = client.get_collection(COLLECTION, embedding_function=None)
            except NotFoundError:
                return []
            count = collection.count()
            if not count:
                return []
            result = collection.query(
                query_embeddings=[vector], n_results=min(count, 15),
                include=["documents", "metadatas", "distances"],
            )
        hits = []
        accepts = getattr(self.embedder, "accepts", None)
        seen_urls = set()
        for item_id, text, meta, distance in zip(
            result["ids"][0], result["documents"][0], result["metadatas"][0], result["distances"][0], strict=True
        ):
            hit = read_passage(item_id, text, meta)
            if hit and hit.source_url not in seen_urls and distance < .94 and (accepts is None or accepts(query, text)):
                hits.append(hit)
                seen_urls.add(hit.source_url)
        if not hits:
            return []
        distinct = []
        remaining = []
        seen_publishers = set()
        pair_requested = all(name in query for name in AMANITA_NAMES)
        for hit in sorted(hits, key=lambda item: (item.source_kind == "encyclopedia", pair_requested and item.id != AMANITA_COMPARISON_ID)):
            publisher = hit.title.partition("｜")[0]
            (remaining if publisher in seen_publishers else distinct).append(hit)
            seen_publishers.add(publisher)
        return (distinct + remaining)[:KB_LIMIT]

    def vision_evidence(self, query: str = "") -> list[KnowledgeHit]:
        with self._client() as client:
            collection = client.get_collection(COLLECTION, embedding_function=None)
            result = collection.get(ids=list(VISION_PASSAGE_IDS), include=["documents", "metadatas"])
        by_id = {
            item_id: hit
            for item_id, text, meta in zip(
                result["ids"], result["documents"], result["metadatas"], strict=True
            )
            if (hit := read_passage(item_id, text, meta)) is not None
        }
        return [by_id[item_id] for item_id in VISION_PASSAGE_IDS if item_id in by_id] + self.query_mushroom_kb(query)


def seed_kb(directory: Path | str | None = None, embedder=None) -> int:
    return MushroomKB(directory, embedder).seed()


def query_mushroom_kb(query: str) -> list[KnowledgeHit]:
    return MushroomKB().query_mushroom_kb(query)


@dataclass(frozen=True)
class ToolContext:
    text: str
    has_photo: bool = False


@dataclass(frozen=True)
class Tool:
    description: str
    run: Callable[[ToolContext], dict]

    def schema(self, name: str) -> dict:
        return {
            "type": "function",
            "function": {
                "name": name,
                "description": self.description,
                "parameters": {"type": "object", "properties": {}, "additionalProperties": False},
            },
        }


def get_nearest_hospital(destination: tuple[float, float, str] = DEFAULT_DESTINATION) -> dict:
    longitude, latitude, label = destination
    if not -180 <= longitude <= 180 or not -90 <= latitude <= 90 or not label.strip():
        raise ValueError("固定导航目的地的坐标或名称无效。")
    params = urlencode({
        "to": f"{longitude},{latitude},{label}",
        "coordinate": "gaode",
        "callnative": "0",
        "src": "mushroom-sentinel",
    })
    return {
        "status": "ok",
        "scope": "fixed_demo_destination",
        "label": f"固定演示目的地 · {label}",
        "url": f"https://uri.amap.com/navigation?{params}",
    }


def inspect_photo_mock(has_photo: bool) -> dict:
    if not has_photo:
        return {"status": "no_photo", "message": "当前没有附加照片。"}
    return {
        "status": "mock",
        "message": "当前附件用于本机预览。图片识别为模拟功能，照片无法作为食用安全依据。",
    }


def build_tools(
    kb: MushroomKB | None = None,
    destination: tuple[float, float, str] = DEFAULT_DESTINATION,
) -> dict[str, Tool]:
    knowledge = kb if kb is not None else MushroomKB()

    def lookup(context: ToolContext) -> dict:
        hits = knowledge.query_mushroom_kb(context.text)
        return {"status": "ok" if hits else "no_evidence", "hits": [asdict(hit) for hit in hits]}

    return {
        "query_mushroom_kb": Tool("检索野生菌图鉴、毒性和安全科普资料。", lookup),
        "get_nearest_hospital": Tool(
            "用户明确请求导航时返回固定演示地点的高德 URI。",
            lambda context: get_nearest_hospital(destination),
        ),
        "inspect_photo_mock": Tool(
            "用户明确要求查看已附加照片时，返回图片识别模拟状态。",
            lambda context: inspect_photo_mock(context.has_photo),
        ),
    }


def main():
    parser = argparse.ArgumentParser(description="构建和查询本地野生菌知识库。")
    parser.add_argument("--db-dir", type=Path, help="覆盖 SENTINEL_KB_DIR。")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("seed", help="写入带已核验来源的野生菌知识摘要。")
    query = commands.add_parser("query", help="检索本地知识片段。")
    query.add_argument("text")
    options = parser.parse_args()
    kb = MushroomKB(options.db_dir)
    try:
        if options.command == "seed":
            print(f"{kb.directory}：{kb.seed()} 条资料")
        else:
            result = [asdict(hit) for hit in kb.query_mushroom_kb(options.text)]
            print(json.dumps(result, ensure_ascii=False, indent=2))
    except ModuleNotFoundError as error:
        if error.name == "chromadb":
            parser.exit(1, "请先安装依赖：python -m pip install chromadb==1.5.9\n")
        raise


if __name__ == "__main__":
    main()
