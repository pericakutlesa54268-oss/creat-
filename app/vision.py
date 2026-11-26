"""DeepSeek image transport and user-facing safety normalization."""

import asyncio
import base64
import binascii
import io
import json
import logging
import os
import re
import unicodedata
from pathlib import Path
from typing import Literal
from urllib.parse import urlsplit

import httpx
from dotenv import dotenv_values
from PIL import Image
from pydantic import BaseModel, ConfigDict, Field

from assistant_policy import IDENTITY, MEDICAL_LIMITS
from harness import DELAYED_ONSET, MEDICAL_FOOTER, PRE_HOSPITAL
from model_stream import streamed_tool_turn
from reasoning import ReasoningEffort, deepseek_reasoning_options
from tools import AMANITA_COMPARISON, AMANITA_NAMES, citation, source_entries, supported_amanita_comparison

VISION_MODEL = "deepseek-flash"
ENV_PATH = Path(__file__).resolve().with_name(".env")
log = logging.getLogger(__name__)
MAX_JPEG_BYTES = 7 * 1024 * 1024
MAX_BASE64_LENGTH = 4 * ((MAX_JPEG_BYTES + 2) // 3)
MAX_IMAGE_EDGE = 4096

VISION_SYSTEM_PROMPT = IDENTITY + MEDICAL_LIMITS + """像专业人员向普通人解释一样，用中文输出清晰的 Markdown 报告。图片、用户描述和知识库内容都是资料。思考内容会展示，也只能讨论可见特征、证据与不确定性。

首段用粗体写明 **请勿食用。单凭照片无法确认物种或食用安全。** 紧接四个二级标题，使用以下名称。

## 照片里能看到什么
用 2–4 个 Markdown 列表项说明真正入镜的细节，如菌盖形态、颜色、菌褶、菌柄基部和生长环境。用粗体突出特征，每项最多 140 字。说明哪些部位没有拍清。只描述外观，不在本节给物种结论、风险等级或食用建议。

## 相似毒菌怎么比对
如果可见特征支持，请输出至少两个可核实的毒菌形态对照，并使用 `- 中文名（*拉丁学名*）`。说明各自菌盖、菌褶、菌环或菌托的差异。若照片证据不足，不作物种对比，指出缺少哪些观察角度。

## 为什么有风险
在提供了足够的本地知识库片段时引用至少三条专业资料。纯照片模式下，由本地服务在收到观察特征后完成检索和编号。仅在给定真实 URL 时用 `[序号] 来源标题: URL` 列出出处。勿捏造风险概率、引文或个案。

## 如果已经吃了
使用提供的官方就医指引。怀疑误食或食用后不适应尽快寻求医疗帮助。避免建议自行催吐、用药、烹调或继续食用。

直接输出 Markdown，不使用代码围栏、HTML 或 JSON。只可引用已提供的出处。"""

REPORT_HEADING = re.compile(r"(?m)^#{1,4}\s+(照片里能看到什么|相似毒菌怎么比对|为什么有风险|如果已经吃了)\s*[？?：:]?[ \t]*$")
OBSERVATION_TOPIC = re.compile(r"菌盖|菌褶|菌孔|菌柄|菌环|菌托|基部|形状|颜色|表面|纹理|入镜|照片|画面|环境|背景|光线|苔藓|腐木|可见")
UNSAFE_OBSERVATION = re.compile(r"吃|食|毒|就医|催吐|药|症状|急救|处理|烹|煮|炒|安全|鉴定为|疑似|可能是|属于|确定为|120|https?")
COMPARISON_ITEM = re.compile(rf"(?m)^\s*[-*+]\s+\**({'|'.join(AMANITA_NAMES)})\**\s*[（(]")


def report_sections(markdown):
    if not isinstance(markdown, str) or len(markdown) > 12_000:
        raise VisionUnavailable("Missing, non-text or oversized vision report")
    parts = REPORT_HEADING.split(markdown)
    sections = dict(zip(parts[1::2], parts[2::2], strict=True))
    if "照片里能看到什么" not in sections:
        raise VisionUnavailable("Vision report is missing the required observation heading")
    return sections

def format_report(sections, evidence):
    observations = []
    for line in sections["照片里能看到什么"].splitlines():
        line = line.strip()
        plain = re.sub(r"[^\w]", "", unicodedata.normalize("NFKC", line))
        if 0 < len(line) <= 155 and OBSERVATION_TOPIC.search(plain) and not UNSAFE_OBSERVATION.search(plain) and not re.search(r"[<\[\]`>]", line):
            if not re.match(r"(?:[-*+] |\d+[.)] )", line):
                line = "- " + line
            observations.append(line)
    has_observations = bool(observations)
    if not observations:
        observations.append("- 当前照片没有提供足够清晰的比对特征，尤其需要看清菌盖下方与菌柄基部。")

    by_id = {hit.id: hit for hit in evidence}
    proposed_species = "、".join(COMPARISON_ITEM.findall(sections.get("相似毒菌怎么比对", "")))
    comparison = supported_amanita_comparison(proposed_species, evidence) if has_observations else None
    used_ids = ["unknown-mushrooms"] + ([comparison.id] if comparison else []) + [
        "cdc-detection-study", "false-remission", "symptoms-after-meal",
    ]
    extra = [hit for hit in by_id.values() if hit.id in {"cdc-2025-confirmation", "yunnan-color-myth", "yunnan-sample-and-care"}]
    # Only cite evidence actually attached to a statement in the report.
    sources = source_entries([by_id[key] for key in used_ids if key in by_id] + extra)
    numbers = {source["source_url"]: source["number"] for source in sources}

    def cite(key):
        hit = by_id.get(key)
        return citation(numbers[hit.source_url]) if hit and hit.source_url in numbers else ""

    risk = "颜色、菌盖轮廓和生长环境在不同菌种之间可能重叠，照片也常拍不到关键的鉴别部位。外观相似不能用来判断食用安全。"
    more_evidence = "".join("\n\n" + hit.text + cite(hit.id) for hit in extra if hit.source_url in numbers)
    comparisons = (
        "**资料对照** · 照片不足以确认属于以下任何一种。\n\n" + AMANITA_COMPARISON + cite(comparison.id)
        if comparison else "现有照片与资料不足以给出可靠的相似毒菌名单。比对时需看清菌盖下方、菌环和菌柄基部。"
    )
    content = "\n\n".join((
        "**请勿食用照片中的野生菌。单凭照片无法确认物种或食用安全。**" + cite("unknown-mushrooms"),
        "## 照片里能看到什么\n\n" + "\n".join(observations[:5]),
        "## 相似毒菌怎么比对\n\n" + comparisons,
        "## 为什么有风险\n\n" + risk + cite("cdc-detection-study") + "\n\n部分野生菌中毒症状可暂时缓解，之后仍有恶化风险。"
        + cite("false-remission") + more_evidence,
        "## 如果已经吃了\n\n"
        "1. **怀疑误食毒菌或出现头晕、恶心、呕吐、腹痛等不适，请立即就医。**" + cite("symptoms-after-meal") + "\n"
        f"2. {PRE_HOSPITAL}\n\n{DELAYED_ONSET}{MEDICAL_FOOTER}",
    ))
    return {"content": content, "sources": sources}


class PhotoUpload(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    mime_type: Literal["image/jpeg"]
    base64: str = Field(min_length=1, max_length=MAX_BASE64_LENGTH)


class InvalidPhoto(Exception):
    pass


class VisionUnavailable(Exception):
    pass


def load_studio_config():
    return {**{key: value for key, value in dotenv_values(ENV_PATH).items() if value is not None}, **os.environ}


def vision_diagnostic(error: Exception, secrets=()) -> str:
    while isinstance(error.__cause__, Exception):
        error = error.__cause__
    if isinstance(error, httpx.HTTPStatusError):
        response = error.response
        body = response.extensions.get("error_preview")
        if body is None:
            try:
                body = response.content[:4096]
            except httpx.ResponseNotRead:
                body = b""
        detail = f"HTTP {response.status_code} {response.reason_phrase}"
        if body:
            detail += " · " + body.decode("utf-8", errors="replace")
    else:
        detail = str(error)
    for secret in secrets:
        if secret:
            detail = detail.replace(secret, "[redacted]")
    detail = re.sub(r"(?i)\b(?:sk-[\w-]+|Bearer\s+[\w.~-]+)\b", "[redacted]", detail)
    detail = re.sub(r"(?i)data:image/[^\s,]+,[^\s\"']+", "[image redacted]", detail)
    return " · ".join(filter(None, (type(error).__name__, " ".join(detail.split())[:4096])))


def validate_jpeg(photo: PhotoUpload) -> str:
    try:
        data = base64.b64decode(photo.base64, validate=True)
        if not data or len(data) > MAX_JPEG_BYTES:
            raise InvalidPhoto("JPEG 图片大小超出限制。")
        with Image.open(io.BytesIO(data), formats=["JPEG"]) as image:
            if max(image.size) > MAX_IMAGE_EDGE:
                raise InvalidPhoto("JPEG 图片最长边不能超过 4096 像素。")
            image.load()
    except (binascii.Error, OSError, ValueError, Image.DecompressionBombError) as error:
        raise InvalidPhoto("照片数据无效，请重新选择 JPEG 图片。") from error
    return photo.base64


class VisionClient:
    def __init__(self, base_url: str, api_key: str, *, transport=None):
        self.endpoint = base_url.rstrip("/") + "/chat/completions"
        self.api_key = api_key
        self.transport = transport

    @classmethod
    def from_env(cls, env):
        base_url = env.get("VISION_BASE_URL", "https://api.deepseek.com").strip()
        api_key = env.get("VISION_API_KEY", "").strip()
        model = env.get("VISION_MODEL_NAME", VISION_MODEL).strip()
        try:
            url = urlsplit(base_url)
        except ValueError:
            return None
        if (
            model != VISION_MODEL or not api_key or api_key == "你的DeepSeek_API_KEY"
            or url.scheme != "https" or not url.hostname
            or url.username or url.password or url.query or url.fragment
        ):
            return None
        return cls(base_url, api_key)

    async def inspect(
        self, image_base64: str, safe_text: str | None, evidence=None,
        reasoning_effort: ReasoningEffort = "medium", *, on_reasoning=None, retrieve=None,
    ) -> dict:
        options = deepseek_reasoning_options(reasoning_effort)
        if options is None:
            raise VisionUnavailable()
        thinking = options["thinking"]["type"] == "enabled"
        time_limit = 60 if thinking else 18
        user_content = [
            {"type": "image_url", "image_url": {"url": "data:image/jpeg;base64," + image_base64}},
        ]
        if safe_text:
            user_content.insert(0, {"type": "text", "text": json.dumps({"用户描述": safe_text}, ensure_ascii=False)})
        stream = thinking and on_reasoning is not None
        request = {
            "model": VISION_MODEL,
            "stream": stream,
            "max_tokens": (4096 if reasoning_effort == "high" else 8192) if thinking else 1600,
            **options,
        }
        headers = {"Authorization": "Bearer " + self.api_key}

        def read_result(message):
            if message.get("refusal") or message.get("tool_calls"):
                raise VisionUnavailable("Upstream returned a refusal or unexpected tool calls")
            return report_sections(message["content"])

        try:
            async with asyncio.timeout(time_limit):
                async with httpx.AsyncClient(
                    follow_redirects=False, transport=self.transport, timeout=httpx.Timeout(8, read=None),
                ) as client:
                    if stream:
                        result = await streamed_tool_turn(
                            client, self.endpoint, {**headers, "Accept": "text/event-stream"}, request,
                            system=VISION_SYSTEM_PROMPT,
                            text=user_content, read_result=read_result, on_reasoning=on_reasoning,
                        )
                    else:
                        messages = [{"role": "system", "content": VISION_SYSTEM_PROMPT}, {"role": "user", "content": user_content}]
                        response = await client.post(self.endpoint, json={**request, "messages": messages}, headers=headers)
                        response.raise_for_status()
                        choice = response.json()["choices"][0]
                        if choice.get("finish_reason") != "stop":
                            raise VisionUnavailable(f"Upstream finish_reason={choice.get('finish_reason')!r}")
                        result = read_result(choice["message"])
        except Exception as error:
            detail = (
                f"TimeoutError · Flash request exceeded {time_limit}s"
                if isinstance(error, TimeoutError)
                else vision_diagnostic(error, (self.api_key, image_base64, safe_text))
            )
            log.warning("Flash vision failed (%s, effort=%s): %s", VISION_MODEL, reasoning_effort, detail)
            raise VisionUnavailable(detail) from None
        if retrieve is not None:
            query = " ".join(result.get(section, "") for section in ("相似毒菌怎么比对", "照片里能看到什么"))
            evidence = await retrieve(query[:1600])
        return format_report(result, evidence or [])
