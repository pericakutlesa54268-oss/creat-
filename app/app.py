import asyncio
import json
import logging
import os
import re
import sqlite3
from time import monotonic
from contextlib import aclosing, asynccontextmanager, suppress
from functools import partial
from pathlib import Path
from typing import Literal
from uuid import UUID

from fastapi import FastAPI, HTTPException, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse, Response, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ConfigDict, Field, model_validator

from assistant_policy import SAFETY, local_report, mixed_question, public_query, route_question
from gateway import Gateway, ModelUnavailable, Provider, SkillRouter, providers_from_env
from harness import Case, DEMO_FIELDS, DEMO_INPUT, UNSAFE_STATEMENTS, cloud_text_or_none
from reasoning import ReasoningEffort
from tools import MushroomKB
from triage import Intake, QUESTIONS
from visit_store import CardConflict, VisitFields, VisitStore
from vision import InvalidPhoto, PhotoUpload, VisionClient, VisionUnavailable, load_studio_config, validate_jpeg
from web_research import DEEPSEEK, WebResearch

ROOT = Path(__file__).resolve().parent
DIST = Path(os.environ.get("SENTINEL_STUDIO_DIST") or ROOT / "dist")
PORT = int(os.environ.get("SENTINEL_STUDIO_PORT", "4173"))
HOST = f"127.0.0.1:{PORT}"
ORIGIN = f"http://{HOST}"
PUBLIC_HOST = os.environ.get("SENTINEL_PUBLIC_HOST", "").strip()
PUBLIC_ORIGIN = os.environ.get("SENTINEL_PUBLIC_ORIGIN", "").strip()
ALLOW_PUBLIC = os.environ.get("SENTINEL_ALLOW_PUBLIC", "").strip().lower() in {"1", "true", "yes"}
_local_only_env = os.environ.get("SENTINEL_LOCAL_ONLY", "").strip().lower()
LOCAL_ONLY = ALLOW_PUBLIC if _local_only_env == "" else _local_only_env in {"1", "true", "yes"}
ALLOWED_HOSTS = {HOST} | ({PUBLIC_HOST} if PUBLIC_HOST else set())
ALLOWED_ORIGINS = {ORIGIN} | ({PUBLIC_ORIGIN} if PUBLIC_ORIGIN else set())
TURN_BODY_LIMIT = 10 * 1024 * 1024
WRITE_BODY_LIMIT = 24_000
TOO_LARGE = "输入过长或缺少长度"
log = logging.getLogger(__name__)


class TurnBodyLimit:
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http" or scope["method"] != "POST" or scope["path"] != "/api/turn":
            await self.app(scope, receive, send)
            return

        size = 0

        async def receive_body():
            nonlocal size
            message = await receive()
            if message["type"] == "http.request":
                size += len(message.get("body", b""))
                if size > TURN_BODY_LIMIT:
                    raise HTTPException(413, TOO_LARGE)
            return message

        await self.app(scope, receive_body, send)


@asynccontextmanager
async def lifespan(app):
    data = Path(os.environ.get("LOCALAPPDATA") or Path.home() / ".local" / "share")
    db_path = os.environ.get("SENTINEL_VISIT_DB") or data / "MushroomSentinel" / "visit-cards.sqlite3"
    app.state.cards = VisitStore(Path(db_path))
    # 公网模式默认切断云端：不读取 .env 密钥，不创建视觉/DeepSeek 客户端。
    config = {} if LOCAL_ONLY else load_studio_config()
    vision = None if LOCAL_ONLY else VisionClient.from_env(config)
    flash = Provider("deepseek_flash", "deepseek-flash", vision.endpoint.removesuffix("/chat/completions"),
                     "deepseek-flash", vision.api_key, True) if vision else None
    app.state.gateway = Gateway(providers_from_env(config, vision_provider=flash))
    direct_api = {DEEPSEEK, DEEPSEEK + "/v1"}
    deepseek_key = (config.get("DEEPSEEK_API_KEY", "").strip()
                    if config.get("DEEPSEEK_BASE_URL", DEEPSEEK).strip().rstrip("/") in direct_api else "")
    app.state.web = WebResearch("" if LOCAL_ONLY else deepseek_key or (
        vision.api_key if vision and vision.endpoint in {
            base + "/chat/completions" for base in direct_api
        } else ""
    ))
    app.state.vision = vision
    app.state.kb = MushroomKB()
    app.state.skill_router = SkillRouter()
    app.state.kb_lock = asyncio.Lock()
    app.state.kb_seeded = False
    app.state.cases = {}
    app.state.intakes = {}
    app.state.active = set()
    yield


app = FastAPI(lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)
app.mount("/assets", StaticFiles(directory=DIST / "assets", check_dir=False), name="assets")
app.add_middleware(TurnBodyLimit)


@app.middleware("http")
async def local_only(request: Request, call_next):
    origin = request.headers.get("origin")
    if not ALLOW_PUBLIC and (
        request.headers.get("host") not in ALLOWED_HOSTS
        or (origin is not None and origin not in ALLOWED_ORIGINS)
        or request.headers.get("sec-fetch-site") in {"cross-site", "same-site"}
    ):
        return JSONResponse({"detail": "请从本地工作台访问"}, status_code=403)
    if request.method in {"POST", "PUT"}:
        if request.headers.get("content-type", "").split(";")[0] != "application/json":
            return JSONResponse({"detail": "需要 JSON 输入"}, status_code=415)
        size = request.headers.get("content-length", "")
        limit = TURN_BODY_LIMIT if request.method == "POST" and request.url.path == "/api/turn" else WRITE_BODY_LIMIT
        if not size.isascii() or not size.isdecimal() or len(size) > len(str(limit)) or int(size) > limit:
            return JSONResponse({"detail": TOO_LARGE}, status_code=413)
    response = await call_next(request)
    response.headers["Cache-Control"] = "no-store"
    response.headers["X-Sentinel-Studio"] = "2"
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Referrer-Policy"] = "no-referrer"
    response.headers["Content-Security-Policy"] = (
        "default-src 'self'; img-src 'self' blob:; object-src 'none'; base-uri 'none'; frame-ancestors 'none'"
    )
    return response


@app.exception_handler(RequestValidationError)
async def invalid_payload(_request, _exc):
    return JSONResponse({"detail": "请检查输入或就诊卡字段"}, status_code=422)


@app.exception_handler(CardConflict)
async def card_conflict(_request, exc):
    return JSONResponse({"detail": str(exc)}, status_code=409)


@app.exception_handler(sqlite3.Error)
async def storage_unavailable(_request, _exc):
    return JSONResponse({"detail": "本机就诊卡存储暂不可用，请重试"}, status_code=503)


@app.get("/")
def index():
    return FileResponse(DIST / "index.html")


@app.get("/guide.jpg")
def guide():
    return FileResponse(ROOT / "guide.jpg")


@app.get("/api/models")
def models():
    if LOCAL_ONLY:
        return [{"id": "local", "label": "本地规则", "location": "local", "accepts_photo": False}]
    return app.state.gateway.models(vision_available=app.state.vision is not None)


class Turn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    case_id: UUID
    action: Literal["message", "sample", "draft"] = "message"
    text: str = Field("", max_length=2500)
    model_provider: str = Field("local", max_length=60)
    reasoning_effort: ReasoningEffort = "medium"
    has_photo: bool = False
    photo: PhotoUpload | None = None
    sample: Literal["before", "after", "dialect"] | None = None

    @model_validator(mode="after")
    def validate_action(self):
        if self.action == "message" and not self.text.strip() and self.photo is None and not self.has_photo:
            raise ValueError("请输入消息或附加照片")
        if self.action != "message" and self.photo is not None:
            raise ValueError("只能在对话中发送照片")
        if self.action == "sample" and not self.sample:
            raise ValueError("请选择示例")
        return self


@asynccontextmanager
async def reserve_case(case_id):
    if case_id in app.state.active:
        raise HTTPException(409, "此会话正在处理，请稍后重试")
    app.state.active.add(case_id)
    try:
        yield
    finally:
        app.state.active.remove(case_id)


@app.get("/api/visit-draft/{case_id}")
def get_draft(case_id: UUID):
    return app.state.cards.get_draft(case_id)


@app.put("/api/visit-draft/{case_id}")
async def save_draft(case_id: UUID, fields: VisitFields):
    async with reserve_case(case_id):
        return await run_in_threadpool(app.state.cards.save_draft, case_id, fields)


@app.post("/api/visit-draft/{case_id}/confirm")
async def confirm(case_id: UUID, fields: VisitFields):
    async with reserve_case(case_id):
        return await run_in_threadpool(app.state.cards.confirm, case_id, fields)


@app.delete("/api/visit-draft/{case_id}", status_code=204)
async def delete_draft(case_id: UUID):
    async with reserve_case(case_id):
        await run_in_threadpool(app.state.cards.delete_draft, case_id)
        return Response(status_code=204)


def sse(event, data):
    return f"event: {event}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n"


def tool(name, state, detail=""):
    return sse("tool", {"name": name, "state": state, "detail": detail})


async def knowledge_lookup(lookup, *args):
    try:
        async with app.state.kb_lock:
            if not app.state.kb_seeded:
                await run_in_threadpool(app.state.kb.seed)
                app.state.kb_seeded = True
            return await run_in_threadpool(lookup, *args)
    except Exception as error:
        log.warning("Local Chroma unavailable: %s", type(error).__name__)
        return None


async def photo_evidence(query):
    return await knowledge_lookup(app.state.kb.vision_evidence, query) or []


async def model_updates(call, thinking):
    if not thinking:
        yield "result", await call()
        return

    chunks = asyncio.Queue(maxsize=16)
    remaining = 24_000

    async def forward(text):
        nonlocal remaining
        if remaining:
            part = text[:remaining]
            remaining -= len(part)
            await chunks.put(part)

    async def produce():
        try:
            return await call(on_reasoning=forward)
        finally:
            if not asyncio.current_task().cancelling():
                await chunks.put(None)

    task = asyncio.create_task(produce())
    try:
        while (chunk := await chunks.get()) is not None:
            yield "reasoning", chunk
        yield "result", await task
    finally:
        if not task.done():
            task.cancel()
        with suppress(asyncio.CancelledError, ModelUnavailable, VisionUnavailable):
            await task


async def draft_events(case_id, case):
    yield tool("sentinel_visit_card", "running", "整理就诊卡草稿")
    try:
        card = await run_in_threadpool(
            app.state.cards.save_draft, case_id, case.draft(), is_demo=case.demo, create=True,
        )
    except sqlite3.Error:
        yield tool("sentinel_visit_card", "failed", "本机存储暂不可用")
        yield sse("status", {"text": "就诊卡草稿尚未保存，请重试。"})
        return
    yield tool("sentinel_visit_card", "done", "草稿已保存到本机" if card["status"] == "draft" else "已读取正式卡")
    yield sse("draft" if card["status"] == "draft" else "visit", card)


async def case_events(req, trace):
    case_id = req.case_id
    case = app.state.cases.get(case_id)
    if case is None:
        if len(app.state.cases) >= 512:
            yield sse("status", {"text": "本次运行的会话数已达上限，请重启工作台。"})
            yield sse("done", {})
            return
        case = Case()
        try:
            card = await run_in_threadpool(app.state.cards.get_draft, case_id)
            case.demo = bool(card and card["is_demo"])
        except sqlite3.Error:
            # 卡片不可读时仍给出行动，且不会发送文本到外部模型。
            case.cloud_blocked = True
        app.state.cases[case_id] = case
    elif req.action == "sample":
        yield sse("status", {"text": "请在新会话打开示例。"})
        yield sse("done", {})
        return

    if req.action == "draft":
        if case.stage == "after" or (
            (intake := app.state.intakes.get(case_id)) and intake.tier in {"RED", "SYMPTOM"}
        ):
            async for frame in draft_events(case_id, case):
                yield frame
        else:
            yield sse("status", {"text": "请先补充餐后情况，再整理就诊卡。"})
        yield sse("done", {})
        return

    text = req.text.strip()
    if req.action == "sample":
        case.demo = True
        text = DEMO_INPUT[req.sample]
        yield sse("input", {"text": text})
        if req.sample == "after":
            case.facts.update(DEMO_FIELDS)

    yield tool("sentinel_action", "running", "执行本地安全规则")
    awaited = case.awaiting
    decision, edited, wants_card = case.local_check(text)
    route = route_question(text) if req.action == "message" and not edited and not wants_card else "safety"
    intake = app.state.intakes.setdefault(case_id, Intake())
    symptoms = intake.symptoms(text, case, public=route != "safety")
    if symptoms:
        trace.update(tier=intake.tier, reasons=list(symptoms), exposure=intake.exposure, intent=intake.intent,
                     followup_round=intake.rounds)
        yield sse("model_route", {"mode": "local", "reason": "urgent"})
        yield sse("action", intake.symptom_action(decision))
        yield tool("sentinel_action", "done", "已生成本地就医指引")
        if req.action == "sample" and req.sample == "after":
            async for frame in draft_events(case_id, case):
                yield frame
        yield sse("done", {})
        return
    tier = None if edited or wants_card else intake.assess(
        text, case, photo=req.has_photo or req.photo is not None, public=route != "safety"
    )
    questions = [QUESTIONS[key] for key in intake.questions]
    trace.update(tier=tier, exposure=intake.exposure, intent=intake.intent,
                 followup_round=intake.rounds, questions=questions)
    if tier == "FOLLOWUP":
        yield sse("tool", {"name": "sentinel_action", "state": "done", "trace_only": True,
                           "detail": " ".join(questions)})
        yield sse("done", {})
        return
    if tier:
        decision = intake.action(decision)
    yield tool("sentinel_action", "done", "本地判断完成")
    if tier in {"HOSPITAL", "OBSERVE"}:
        yield sse("model_route", {"mode": "local", "reason": "local_decision"})
        yield sse("action", decision)
        yield sse("done", {})
        return

    models_allowed = req.reasoning_effort != "none"
    if route in {"identity", "policy", "care"}:
        case.awaiting = awaited
        local_text, public_text = mixed_question(text)
        report = local_report(route, local_text)
        if public_text and not case.demo and not case.cloud_blocked and models_allowed and app.state.web.api_key:
            if query := public_query(public_text):
                trace["network_called"] = True
                extra = await app.state.web.answer(query, enabled=True)
                trace["model_called"] = extra.pop("model_called", False)
                trace["sources"] = extra.pop("source_trace", [])
                report["supplement"] = extra
        yield sse("assistant_report", report)
        yield sse("model_route", {"mode": "local", "reason": "local_policy"})
        yield sse("done", {})
        return
    if (route == "web" and decision["code"] in {"clarify", "withhold", "general"}
        and not case.demo and not req.has_photo and req.photo is None):
        case.awaiting = awaited
        query = public_query(text)
        if case.cloud_blocked or query is None:
            yield sse("assistant_delta", {"text": "请只提供要查询的公开地点、时间或主题，并省略个人资料。"})
            yield sse("model_route", {"mode": "local", "reason": "privacy"})
        else:
            enabled = models_allowed and bool(app.state.web.api_key)
            if enabled:
                trace["network_called"] = True
                yield tool("public_web", "running", "正在检索公开网页")
            report = await app.state.web.answer(query, enabled=enabled)
            trace["model_called"] |= report.pop("model_called", False)
            trace["sources"] = report.pop("source_trace", [])
            if enabled:
                yield tool("public_web", "done" if report["hits"] else "failed", report["source_summary"])
            yield sse("assistant_report", report)
            yield sse("model_route", {"mode": "web" if enabled else "local", "reason": "web_research" if enabled else "web_unavailable"})
        yield sse("done", {})
        return
    if route == "safety" and SAFETY.search(text) and decision["code"] == "clarify":
        if re.search(r"中毒|催吐|偏方|解毒", text):
            decision["body"] = "怀疑误食毒菌，或食用后有任何不适，请立即就医。避免催吐、擅自用药和所谓解毒偏方。请说明是否吃过及出现了什么症状。"
        else:
            decision["title"], guidance = UNSAFE_STATEMENTS["withhold"]
            decision["body"] = guidance + "请说明是否已经吃过，以及有没有出现不适。"
    thinking = req.reasoning_effort in {"high", "max"}
    provider = app.state.gateway.provider(req.model_provider) if models_allowed else None
    reason = "local_decision"
    if case.demo:
        reason = "demo"
    elif not models_allowed:
        reason = "reasoning_none"
    elif req.model_provider == "local":
        reason = "local_selected"
    elif provider is None:
        reason = "unavailable"
    used_model = None
    if (
        provider and not tier and not case.cloud_blocked and not case.demo and not edited and not wants_card
        and decision["code"] in {"clarify", "general", "withhold"}
    ):
        filtered = cloud_text_or_none(text)
        if filtered:
            yield tool("fact_extraction", "running", f"{provider.label} · 正在提取本轮信息")
            try:
                trace["model_called"] = True
                extract = partial(app.state.gateway.extract_stream, provider, filtered, req.reasoning_effort)
                async with aclosing(model_updates(extract, thinking and provider.supports_deepseek_effort)) as updates:
                    async for event, value in updates:
                        if event == "reasoning":
                            yield sse("reasoning", {"scope": "text", "text": value})
                        else:
                            case.apply_facts(value.model_copy(update={"stage": "unknown", "symptoms": "unknown",
                                                                     "suspected_poison": False}), filtered)
            except ModelUnavailable:
                if thinking:
                    yield sse("reasoning_done", {"scope": "text"})
                yield tool("fact_extraction", "failed", "已回退至本地规则")
                reason = "unavailable"
            else:
                if thinking:
                    yield sse("reasoning_done", {"scope": "text"})
                used_model = provider.label
                yield tool("fact_extraction", "done", f"{provider.label} · 事实提取完成")
                yield tool("sentinel_action", "done", "已根据提取结果更新行动")
        elif text and not provider.local:
            reason = "privacy"

    yield sse("action", decision)
    if req.photo is None and ("白葱" in text or SkillRouter.match_local_intent(text) == "query_mushroom_kb"):
        yield tool("mushroom_kb", "running", "查询本地多源知识库")
        query = "白葱菌 野生菌能不能吃 品种不明 食用安全" if "白葱" in text else text
        hits = await knowledge_lookup(app.state.kb.query_mushroom_kb, query)
        if hits:
            report_provider = provider if not case.demo and not case.cloud_blocked else None
            report_text = cloud_text_or_none(text) if report_provider else None
            trace["model_called"] |= bool(report_text)
            report, _, model_selected = await app.state.skill_router.render_knowledge(
                text, hits, report_provider, report_text,
            )
            if model_selected:
                used_model = report_provider.label
            yield sse("kb_evidence", report)
            yield tool("mushroom_kb", "done", f"已找到 {len(report['hits'])} 个独立来源")
        else:
            yield tool("mushroom_kb", "failed", "未取得相关知识库资料")
            yield sse("status", {"text": "本次未检索到可引用资料，请先查看行动卡。"})
    if (
        provider is not None and provider.id == "deepseek_flash" and req.photo is not None
        and not case.demo and not case.cloud_blocked
    ):
        if app.state.vision is None:
            yield sse("status", {"text": "照片分析服务未配置。"})
            reason = "unavailable"
        else:
            yield tool("sentinel_vision", "running", "deepseek-flash · 正在分析照片")
            try:
                image_base64 = await run_in_threadpool(validate_jpeg, req.photo)
                trace["model_called"] = True
                inspect = partial(app.state.vision.inspect, image_base64, cloud_text_or_none(text),
                                  reasoning_effort=req.reasoning_effort, retrieve=photo_evidence)
                async with aclosing(model_updates(inspect, thinking)) as updates:
                    async for event, value in updates:
                        if event == "reasoning":
                            yield sse("reasoning", {"scope": "vision", "text": value})
                        else:
                            result = value
            except InvalidPhoto as error:
                yield tool("sentinel_vision", "failed", str(error))
                yield sse("status", {"text": str(error)})
            except VisionUnavailable as error:
                if thinking:
                    yield sse("reasoning_done", {"scope": "vision"})
                yield tool("sentinel_vision", "failed", "视觉服务未返回有效结果")
                yield sse("status", {"text": "未取得照片分析结果，请查看行动卡。", "vision_error": str(error)})
                reason = "unavailable"
            else:
                if thinking:
                    yield sse("reasoning_done", {"scope": "vision"})
                used_model = "deepseek-flash"
                yield sse("vision_result", result)
                yield tool("sentinel_vision", "done", "deepseek-flash · 已返回照片风险线索")
    if used_model:
        yield sse("model_route", {"mode": "model", "label": used_model})
    else:
        yield sse("model_route", {"mode": "local", "reason": reason})
    if wants_card and case.stage == "after":
        async for frame in draft_events(case_id, case):
            yield frame
    yield sse("done", {})


@app.post("/api/turn")
async def turn(req: Turn):
    # 只有已配置别名能路由。失效的选项回退到本地，仍先执行高危判断。
    if LOCAL_ONLY:
        req.model_provider = "local"
    if req.case_id in app.state.active:
        raise HTTPException(409, "此会话正在处理，请稍后重试")

    async def events():
        if req.case_id in app.state.active:
            yield sse("status", {"text": "此会话正在处理，请稍后重试。"})
            yield sse("done", {})
            return
        async with reserve_case(req.case_id):
            started = monotonic()
            trace = {"case_id": str(req.case_id), "tier": None, "reasons": [], "model_called": False,
                     "network_called": False, "followup_round": 0, "questions": [], "sources": []}
            async for frame in case_events(req, trace):
                if frame.startswith("event: done\n"):
                    yield sse("turn_record", {**trace, "elapsed_ms": round((monotonic() - started) * 1000)})
                yield frame

    return StreamingResponse(
        events(), media_type="text/event-stream",
        headers={"X-Accel-Buffering": "no"},
    )
