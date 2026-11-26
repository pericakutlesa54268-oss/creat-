import React, { useEffect, useLayoutEffect, useRef, useState } from "react";
import { flushSync } from "react-dom";
import { createRoot } from "react-dom/client";
import ReactMarkdown from "react-markdown";
import rehypeSanitize from "rehype-sanitize";
import { iconPaths } from "./icons.js";
import { cardPath, latestCardKey, request, streamTurn } from "./api.js";
import { photoWarning, savePhotoRiskCard } from "./photo-risk-card.js";
import { compressPhoto } from "./photo-upload.js";
import { ReasoningPicker } from "./reasoning-picker.jsx";
import { ModelPicker } from "./model-picker.jsx";
import "./studio.css";

const LOCAL = { id: "local", label: "本地规则", location: "local" };
const TEXT_LIMIT = 2500;
const PHOTO_LIMIT = 10 * 1024 * 1024;
const TEXT_FILE_TYPES = /\.(txt|md|csv|json)$/i;
const DEMO_MARKER = /模拟(?:案例|用例|演示)|【模拟】/;
const hasDraggedFiles = event => Array.from(event.dataTransfer?.types || []).includes("Files");
const NOTICE = "https://www.ynjc.gov.cn/jcqzfxxgk/tzgg4403/20260518/1662848.html";
const views = { chat: ["安全对话", "chat"], cases: ["示例场景", "flask"], cards: ["就诊卡", "file"], trace: ["运行记录", "route"] };
const fields = {
  eatenAt: "进食时间", food: "食用情况", symptomText: "出现过的症状", symptomAt: "症状开始时间",
  course: "症状变化", people: "同餐情况", sample: "剩样情况",
};
const tools = {
  sentinel_action: "安全规则", fact_extraction: "模型事实提取", sentinel_visit_card: "就诊卡工具",
  sentinel_vision: "照片风险评估", mushroom_kb: "本地知识库", public_web: "公开网页检索",
};
const runStates = { running: "执行中", done: "已完成", failed: "未完成" };
const demos = [
  ["after", "pulse", "🔴 吃了见手青，现在有点晕", "长辈送来的野生菌，饭后有人出现幻觉/恶心"],
  ["before", "leaf", "🟢 赶集买的白葱菌，能不能吃？", "市场买回来的未知菌种，拿不准毒性"],
  ["dialect", "chat", "🟡 肚子绞疼，土话求助", "极度口语化，测试 AI 方言识别能力"],
];
const chatEntries = [
  { id: "before", icon: "leaf", title: "餐前看风险", detail: "确认野生菌来源和食用情况" },
  { id: "after", icon: "pulse", title: "餐后求助", detail: "描述餐后不适，查看下一步" },
  { id: "visit", icon: "file", title: "体验就诊卡", detail: "用模拟案例核对就诊信息" },
];
const guides = {
  before: ["这批野生菌从哪里来？", [
    ["来源不明", "这批来源不明的野生菌还没吃。"],
    ["从市场买的", "这批从市场买来的野生菌还没吃，品种不确定。"],
  ]],
  after: ["吃过野生菌后，有出现过不适吗？", [
    ["出现过不适", "我吃过野生菌，之后出现过不适。"],
    ["目前没有不适", "我吃过野生菌，目前没有出现不适。"],
    ["情况不清楚", "我吃过野生菌，症状情况暂不清楚。"],
  ]],
};
const destination = "云南省第一人民医院急诊";
const navigation = "https://uri.amap.com/navigation?" + new URLSearchParams({
  to: "102.707326,25.032513," + destination, callnative: "1", src: "mushroom-sentinel", coordinate: "gaode",
});
const emergencySearch = "https://uri.amap.com/search?" + new URLSearchParams({
  keyword: "医院急诊", view: "list", callnative: "1", src: "mushroom-sentinel",
});

function storedCardId() {
  try {
    const value = localStorage.getItem(latestCardKey);
    return value && /^[\da-f]{8}(-[\da-f]{4}){3}-[\da-f]{12}$/i.test(value) ? value : null;
  } catch { return null; }
}

function rememberCard(id) {
  try {
    if (id) localStorage.setItem(latestCardKey, id);
    else localStorage.removeItem(latestCardKey);
  } catch { /* 当前会话仍可继续。 */ }
}

function newCase(guide = null, id = crypto.randomUUID()) {
  const title = chatEntries.find(entry => entry.id === guide)?.title || "";
  return { id, guide, title, userTitle: "", messages: [], trace: [], decision: null, modelRoute: null,
    reasoning: {}, card: null, draftEdits: null, demo: false };
}

function firstUsefulSentence(text = "") {
  const clean = text.replace(/^(?:【模拟】|模拟(?:案例|用例|演示))\s*[:：]?\s*/, "");
  const first = clean.split(/[，,。！？!?；;\n]/).map(part => part.trim()).find(part =>
    part && !/^(?:你好|您好|嗨|哈喽|在吗|你是(?:谁|什么)?)$/.test(part)
  );
  const characters = Array.from(first || "");
  return characters.length > 24 ? characters.slice(0, 24).join("") + "…" : characters.join("");
}

function Icon({ name, className = "" }) {
  return <i className={className} data-icon={name}><svg viewBox="0 0 24 24" fill="none" stroke="currentColor"
    strokeWidth="1.65" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"
    dangerouslySetInnerHTML={{ __html: iconPaths[name] || "" }} /></i>;
}

function Call120({ demo, className = "emergency", label = "拨打 120" }) {
  const [simulated, setSimulated] = useState(false);
  return demo
    ? <button type="button" className={className} onClick={() => setSimulated(true)}><Icon name="phone" />{simulated ? "模拟拨号已触发" : "模拟拨打 120"}</button>
    : <a className={className} href="tel:120"><Icon name="phone" />{label}</a>;
}

function UrgentAlert({ action, demo }) {
  return <div className="urgent-alert">
    <span className="urgent-frame" aria-hidden="true" />
    <div className="urgent-alert-copy" role="alert">
      <Icon name="pulse" />
      <div><strong>{demo ? "模拟高危预警 · " : ""}{action.title}</strong><p>现在就行动。症状缓解了，也别耽搁就医。</p></div>
    </div>
    <Call120 demo={demo} className="emergency urgent-call" />
  </div>;
}

function PhotoTransferDialog({ photo, available, onCancel, onConfirm }) {
  const dialog = useRef(null);
  useLayoutEffect(() => {
    const node = dialog.current;
    node.showModal();
    return () => node.close();
  }, []);
  return <dialog className="photo-transfer" ref={dialog} aria-labelledby="photo-transfer-title"
    onCancel={event => { event.preventDefault(); onCancel(); }}>
    <h2 id="photo-transfer-title">新建独立识图会话</h2>
    <p>当前处于急救指导中。确认后将开启独立的识图会话，发送刚选的照片。</p>
    <img src={photo.url} alt="待迁移的照片" />
    {!available && <p role="status">Flash 暂不可用，所选照片仍保留在本机。</p>}
    <div className="photo-transfer-actions">
      <button type="button" className="secondary" onClick={onCancel} autoFocus>取消</button>
      <button type="button" className="primary" disabled={!available} onClick={onConfirm}><Icon name="camera" />新建看图会话</button>
    </div>
  </dialog>;
}

const markdownElements = ["p", "h2", "h3", "h4", "strong", "em", "ol", "ul", "li", "blockquote", "code", "br", "a"];

function validSourceUrl(value) {
  if (typeof value !== "string" || !value.startsWith("https://") || /[\s\\]/.test(value)) return false;
  try {
    const url = new URL(value);
    return url.protocol === "https:" && !url.username && !url.password && !url.port &&
      /^(?:[a-z0-9](?:[a-z0-9-]*[a-z0-9])?\.)+[a-z]{2,63}$/.test(url.hostname) &&
      !/\.(?:localhost|local|test|invalid)$/.test(url.hostname);
  } catch { return false; }
}

function EvidenceReport({ content, hits, hideSources = false }) {
  const sources = (hits || []).filter(source => Number.isInteger(source.number) && source.number > 0 && validSourceUrl(source.source_url));
  return <>
    {content && <div className="markdown-body"><ReactMarkdown rehypePlugins={[rehypeSanitize]}
      allowedElements={markdownElements} skipHtml unwrapDisallowed components={{
        a({ href, children }) {
          const number = Number(href?.match(/^#source-([1-9]\d*)$/)?.[1]);
          const source = sources.find(item => item.number === number);
          return source ? <a href={source.source_url} target="_blank" rel="noopener noreferrer" className="inline-citation"
            aria-label={`打开来源 ${number}（新标签页）`}>[{number}]</a> : <>{children}</>;
        },
      }}>{content}</ReactMarkdown></div>}
    {!hideSources && sources.length > 0 && <section className="markdown-sources" aria-label="参考来源">
      <h3>参考来源</h3>
      <ol>{sources.map(source => <li key={source.number}>
        <a href={source.source_url} target="_blank" rel="noopener noreferrer">
          <span className="source-number">[{source.number}]</span>
          <span><strong>{source.title}<span className="source-url">: {source.source_url}</span></strong>
            {source.site && <small>{source.site} · {source.date} · {source.official ? "官方" : "非官方"}{source.trusted ? "" : " · 线索"}</small>}
            {!source.site && <small>{source.excerpt}</small>}</span>
          <Icon name="arrow-right" />
        </a>
      </li>)}</ol>
    </section>}
  </>;
}

const sourceLabels = { official: "官方", authority: "权威媒体", general: "一般", unverified: "未核实" };

function WebSourceList({ report }) {
  if (!report.source_summary) return null;
  const rows = report.groups || [];
  const unchecked = rows.flatMap(group => group.events.flatMap(event => [event.primary, ...event.similar]))
    .filter(item => !item.number);
  const verified = item => item.number && validSourceUrl(item.source_url);
  const row = item => <>
    {item.number && `[${item.number}]｜`}{item.title}｜{item.site}{item.date && `｜${item.date}`}
    {item.reprints > 0 && item.status !== "failed" && item.status !== "invalid" && `｜另有 ${item.reprints} 条转载`}
  </>;
  const openLink = item => <a key={item.number} href={item.source_url} target="_blank" rel="noopener noreferrer">{row(item)}</a>;
  return <details className="web-sources" aria-label="参考来源">
    <summary><span className="source-desktop">{report.source_summary}</span>
      <span className="source-mobile">来源 {report.source_count}</span></summary>
    {Object.entries(sourceLabels).filter(([grade]) => grade !== "unverified").map(([grade, label]) => {
      const sets = rows.filter(group => group.events.some(event => event.primary.grade === grade && verified(event.primary)));
      if (!sets.length) return null;
      return <section key={grade} className="web-source-group">
        <h4>【{label}】</h4>
        {sets.map(group => {
          const links = group.events.filter(event => event.primary.grade === grade && verified(event.primary)).map(event =>
            <div key={event.primary.event_id} className="web-source-row">
              {openLink(event.primary)}
              {event.similar.length > 0 && <small>同站同类 {event.similar.length + 1} 条</small>}
              <details><summary>查看链接与摘录</summary>
                <small>{event.primary.source_url}</small>
                {event.primary.excerpt && <small>{event.primary.excerpt}</small>}
              </details>
            </div>);
          return group.events.length > 1
            ? <details key={group.events[0].primary.event_id}><summary>同主题 {group.events.length} 条（跨站）</summary>{links}</details>
            : links;
        })}
      </section>;
    })}
    {unchecked.length + (report.hidden_count || 0) > 0 && <details className="web-source-group">
      <summary>另有 {unchecked.length + (report.hidden_count || 0)} 条未校验来源（仅计入统计，不提供链接）</summary>
      {Object.entries(sourceLabels).map(([grade, label]) => {
        const items = unchecked.filter(item => item.grade === grade);
        if (!items.length) return null;
        const list = rows.flatMap(group => {
          const events = group.events.map(event => {
            const members = [event.primary, ...event.similar].filter(item => !item.number && item.grade === grade);
            if (!members.length) return null;
            const lines = members.map((item, index) => <li key={index}>{row(item)}</li>);
            return event.similar.length
              ? <details key={event.primary.event_id}><summary>同站同类 {event.similar.length + 1} 条</summary><ul>{lines}</ul></details>
              : <ul key={event.primary.event_id}>{lines}</ul>;
          }).filter(Boolean);
          return group.events.length > 1 && events.length
            ? [<details key={group.events[0].primary.event_id}><summary>同主题 {group.events.length} 条（跨站）</summary>{events}</details>]
            : events;
        });
        return grade === "unverified"
          ? <details key={grade}><summary>【{label}】</summary>{list}</details>
          : <section key={grade}><h4>【{label}】</h4>{list}</section>;
      })}
    </details>}
    {report.truncated && <small>共 {report.source_count} 条</small>}
  </details>;
}

function MarkdownMessage({ report, photo, reasoning }) {
  return <article className="markdown-message" aria-label="照片风险评估">
    <header className="markdown-author"><span className="markdown-avatar"><Icon name="mushroom" /></span><strong>菌子哨兵</strong></header>
    <div className="markdown-reply">
      {photo && <figure className="markdown-photo"><img src={photo} alt="本轮评估的照片" /></figure>}
      {reasoning && <ThinkingPanel reasoning={reasoning} />}
      {report ? <EvidenceReport content={report.content} hits={report.sources} />
        : <p className="markdown-pending" role="status">正在整理照片报告…</p>}
    </div>
  </article>;
}

function KbEvidenceCard({ report }) {
  return <article className="knowledge-report" aria-label="官方依据">
    <h3 className="text-lg font-bold">野生菌知识库</h3>
    <EvidenceReport content={report.content} hits={report.hits} />
  </article>;
}

function AssistantReport({ report }) {
  const label = report.mode === "web" ? "模式 B · 联网综合" : "模式 A · 本地规则";
  const web = report.mode === "web";
  return <article className="knowledge-report" aria-label={label}>
    <h3 className="text-lg font-bold">{label}</h3>
    <EvidenceReport content={report.content} hits={report.hits} hideSources={web} />
    {web && <WebSourceList report={report} />}
    {report.supplement && <section aria-label="实时检索·未入库">
      <h4>实时检索·未入库</h4>
      <EvidenceReport content={report.supplement.content} hits={report.supplement.hits} hideSources />
      <WebSourceList report={report.supplement} />
    </section>}
    {report.care && <div className="card-actions">
      <Call120 demo={false} />
      <a href={emergencySearch} target="_blank" rel="noopener noreferrer" className="secondary">在地图上找急诊</a>
    </div>}
  </article>;
}

function ThinkingPanel({ reasoning }) {
  const content = useRef(null);
  useLayoutEffect(() => {
    if (content.current && !reasoning.finished) content.current.scrollTop = content.current.scrollHeight;
  }, [reasoning.text, reasoning.finished]);
  const seconds = Math.max(0, (reasoning.lastAt - reasoning.startedAt) / 1000).toLocaleString("zh-CN", { maximumFractionDigits: 1 });
  return <details className="thinking-panel">
    <summary>{reasoning.finished ? `已思考（用时 ${seconds} 秒）` : "正在思考…"}</summary>
    <pre ref={content}>{reasoning.text}</pre>
    <small>这是模型的分析过程，请以行动卡为准。</small>
  </details>;
}

function ActionCard({ action, demo, canDraft, card, onDraft, onOpen, onClarify, busy }) {
  const red = action.tier === "RED" || (!action.tier && action.should_interrupt);
  const symptom = action.tier === "SYMPTOM";
  const navigationButton = <a href={demo ? navigation : emergencySearch} target="_blank" rel="noopener noreferrer" className="secondary">
    {demo ? "预览演示路线" : symptom ? "急诊导航（现在出发）" : "急诊导航"}
  </a>;
  return <article className={"action-card " + (red ? "urgent" : "")}>
    <p className="card-kind">{demo ? "行动卡 · 模拟案例" : "行动卡"}</p>
    <h3 className="text-lg font-bold">{action.title}</h3>
    <p>{action.body}</p>
    {action.risk_hint && <p>{action.risk_hint}</p>}
    <div className="card-actions">
      {red && <Call120 demo={demo} />}
      {(red || symptom || ["HOSPITAL", "OBSERVE"].includes(action.tier)) && navigationButton}
      {symptom && <Call120 demo={demo} className="secondary" label="无法自行安全前往时拨打 120" />}
      {action.source && <a href={action.source} className="text-button" target="_blank" rel="noopener noreferrer">查看官方依据 ↗</a>}
      {canDraft && (card
        ? <button type="button" className="secondary" onClick={onOpen}>打开就诊卡</button>
        : <button type="button" className="secondary" disabled={busy} onClick={onDraft}>整理就诊卡</button>)}
    </div>
    {action.details && <details className="action-details"><summary>查看院前禁忌和下一步</summary><p>{action.details}</p></details>}
    {onClarify && !action.tier && action.code === "possible_risk" && <div className="quick-examples">
      {[
        ...guides.after[1].slice(0, 2),
        ...(action.stage === "after" ? [] : [["还没吃", "这批野生菌还没吃。"]]),
      ].map(([label, text]) => <button key={label} type="button" disabled={busy} onClick={() => onClarify(text)}>{label}</button>)}
    </div>}
  </article>;
}

function PanelHeader({ view, detail, children }) {
  const [title, icon] = views[view];
  return <header className="panel-header">
    <div className="panel-title"><span className="panel-mark"><Icon name={icon} /></span>
      <div><h2 id={view + "-heading"} className="panel-heading" tabIndex={-1}>{title}</h2>{detail && <p>{detail}</p>}</div>
    </div>
    {children}
  </header>;
}

function VisitCardEmpty({ canDraft, busy, onDraft, onSample }) {
  return <div className="detail-body">
    <div className="detail-empty">
      <span className="detail-mark"><Icon name="file" /></span>
      <div>
        <h3>还没有就诊卡</h3>
        <p>{canDraft ? "本次会话已有餐后信息，可以整理成就诊卡草稿。" : "完成餐后求助后，可整理进食时间、症状和同餐情况。"}</p>
        <button type="button" className="primary detail-cta" disabled={canDraft && busy} onClick={canDraft ? onDraft : onSample}>
          {canDraft ? "整理就诊卡" : "体验餐后示例"}<Icon name="arrow-right" />
        </button>
      </div>
    </div>
    <ol className="detail-preview" aria-label="就诊卡流程">
      <li><Icon name="chat" /><div><strong>描述情况</strong><span>进食与不适发生的经过</span></div></li>
      <li><Icon name="file" /><div><strong>核对草稿</strong><span>补充已知信息，未知可留空</span></div></li>
      <li><Icon name="check" /><div><strong>生成就诊卡</strong><span>可复制给医护人员核实</span></div></li>
    </ol>
  </div>;
}

function RunHistory({ events, onSample }) {
  return <div className="detail-body">
    {events.length ? <ol className="run-list" aria-label="本次工具调用">
      {events.map(event => <li className="run-row" key={event.id} data-state={event.state}>
        <span className="run-mark"><Icon name={event.state === "done" ? "check" : event.state === "failed" ? "info" : "activity"} /></span>
        <div><strong>{tools[event.name] || event.name}</strong><p>{event.detail}</p>
          {event.record && <details className="trace-record"><summary>查看本轮分流与来源</summary><pre>{JSON.stringify(event.record, null, 2)}</pre></details>}
          {event.diagnostic && <details><summary>Flash 调试信息</summary><p style={{ overflowWrap: "anywhere" }}>{event.diagnostic}</p></details>}
          <code>{event.name}</code></div>
        <span className="run-state">{runStates[event.state] || "状态未知"}</span>
      </li>)}
    </ol> : <>
      <div className="detail-empty">
        <span className="detail-mark"><Icon name="route" /></span>
        <div>
          <h3>还没有运行记录</h3>
          <p>发送消息后，这里会显示实际执行的规则、工具和结果。</p>
          <button type="button" className="primary detail-cta" onClick={onSample}>试跑餐后示例<Icon name="arrow-right" /></button>
        </div>
      </div>
      <div className="trace-preview">
        <h4>工具调用示例</h4>
        <ol className="detail-preview" aria-label="工具调用示例">
          <li><Icon name="pulse" /><div><strong>安全规则</strong><span>先判断是否需要紧急行动</span></div></li>
          <li><Icon name="activity" /><div><strong>模型事实提取</strong><span>按需提取与判断有关的信息</span></div></li>
          <li><Icon name="file" /><div><strong>就诊卡工具</strong><span>在餐后流程中整理草稿</span></div></li>
        </ol>
      </div>
    </>}
  </div>;
}

function ChatWelcome({ onStart, onSample }) {
  return <div className="harness-welcome">
    <span className="harness-symbol"><Icon name="mushroom" /></span>
    <h2 id="chat-heading" tabIndex={-1}>说说这批菌的情况</h2>
    <p>选择一个场景，或在下方直接描述。</p>
    <div className="harness-entries" role="group" aria-label="场景引导">
      {chatEntries.map(({ id, icon, title, detail }) => <button
        key={id}
        type="button"
        className="harness-entry"
        onClick={() => id === "visit" ? onSample("after") : onStart(id)}
      >
        <span className="harness-entry-icon"><Icon name={icon} /></span>
        <span className="harness-entry-copy"><strong>{title}</strong><span>{detail}</span></span>
        <Icon name="arrow-right" className="harness-entry-arrow" />
      </button>)}
    </div>
  </div>;
}

function Composer({ prompt, setPrompt, attachment, addAttachment, clearAttachment, reading, models, selected, chooseModel,
  reasoningEffort, setReasoningEffort, busy, onSend, error, setError, demo, urgent, canSendPhoto, textTooLong, dragging, modelRoute }) {
  const photoInput = useRef(null);
  const fileInput = useRef(null);
  const composing = useRef(false);
  const recognition = useRef(null);
  const [listening, setListening] = useState(false);
  const [speechNote, setSpeechNote] = useState("");
  const [savingPhoto, setSavingPhoto] = useState(false);
  useEffect(() => () => {
    const session = recognition.current;
    recognition.current = null;
    session?.abort();
  }, []);

  function toggleSpeech() {
    if (recognition.current) {
      recognition.current.stop();
      return;
    }
    const SpeechRecognition = window.SpeechRecognition || window.webkitSpeechRecognition;
    if (!SpeechRecognition) {
      setSpeechNote("此浏览器无法转写。可以直接打字或使用系统语音键盘。");
      return;
    }

    const session = new SpeechRecognition();
    const original = prompt.trimEnd();
    recognition.current = session;
    session.lang = "zh-CN";
    session.interimResults = true;
    session.continuous = true;
    let hadText = false;
    let failed = false;
    session.onresult = event => {
      if (recognition.current !== session) return;
      const transcript = Array.from(event.results, result => result[0].transcript).join("").trim();
      if (transcript) {
        hadText = true;
        setPrompt([original, transcript].filter(Boolean).join("\n").slice(0, TEXT_LIMIT));
      }
    };
    session.onerror = event => {
      if (recognition.current !== session) return;
      failed = true;
      setSpeechNote(event.error === "not-allowed"
        ? "麦克风权限未开启。请允许麦克风访问，或直接打字。"
        : "语音转写暂不可用，可以直接打字。");
    };
    session.onend = () => {
      if (recognition.current !== session) return;
      recognition.current = null;
      setListening(false);
      if (!failed) setSpeechNote(hadText ? "请核对转写文字，再点发送。" : "没听到清楚的话，可以再试一次。");
    };
    try {
      session.start();
      setListening(true);
      setSpeechNote("正在听。识别到的文字会出现在输入框。");
    } catch {
      recognition.current = null;
      setListening(false);
      setSpeechNote("未能启动语音转写，可以直接打字。");
    }
  }

  function chooseFile(event) {
    const file = event.target.files[0];
    event.target.value = "";
    if (file) addAttachment(file);
  }

  const photo = attachment?.kind === "photo" ? attachment : null;
  const documentFile = attachment?.kind === "text" ? attachment : null;
  const flash = models.find(model => model.accepts_photo);
  const disabled = busy || listening || reading || textTooLong || (!prompt.trim() && !attachment);
  const problem = error || (textTooLong ? `消息和附件合计最多 ${TEXT_LIMIT} 字，请缩短输入。` : "");
  const localRoutes = {
    urgent: "本轮由本地紧急规则处理。",
    demo: "本轮使用本地模拟流程。",
    reasoning_none: "本轮使用极速档和本地规则。",
    unavailable: "本轮模型不可用，已回退至本地规则。",
    privacy: "本轮信息保留在本机，由本地规则处理。",
    local_policy: "本轮由本地规则处理。",
    web_unavailable: "本轮未能联网检索。",
  };
  const status = modelRoute?.mode === "model" ? `本轮已调用 ${modelRoute.label}。${urgent ? "后续由本地急救流程接管。" : ""}`
    : modelRoute?.mode === "web" ? "本轮使用公开网页检索。"
    : modelRoute ? localRoutes[modelRoute.reason] || "本轮由本地安全规则处理。"
    : busy ? "正在判断本轮处理方式…"
    : demo ? "模拟会话使用本地规则。选择云端模型可开启真实会话。"
    : urgent ? "高危会话由本地规则直接处理。"
    : reasoningEffort === "none" ? "极速档仅使用本地规则。调整思考等级后可启用所选模型。"
    : selected.location === "cloud" ? "公开问题可联网查询。风险评估仅向模型发送符合条件的本轮文字。"
    : "公开问题可联网查询。就诊卡保存在本机。";
  return <div className="compose-wrap">
    <form className={"composer" + (dragging ? " composer-dragging" : "")} aria-busy={busy || reading} onSubmit={event => {
      event.preventDefault();
      if (!disabled) onSend();
    }}>
      <div className="input-shortcuts">
        <button className="input-shortcut" type="button" disabled={busy} onClick={() => photoInput.current.click()}>
          <Icon name="camera" /><span><strong>拍照看风险</strong><small>选取或拖入照片</small></span>
        </button>
        <button className="input-shortcut" type="button" aria-pressed={listening} disabled={busy && !listening} onClick={toggleSpeech}>
          <Icon name="mic" /><span><strong>{listening ? "停止听写" : "说给我听"}</strong><small>浏览器转写 · 可能联网</small></span>
        </button>
      </div>
      {speechNote && <p className="speech-note" role="status">{speechNote}</p>}
      <label className="sr-only" htmlFor="prompt">描述你的情况</label>
      <textarea id="prompt" className="field-sizing-content" rows={1} maxLength={TEXT_LIMIT}
        value={prompt} placeholder="例如：中午吃了野生菌，下午开始恶心…"
        readOnly={listening} onChange={event => setPrompt(event.target.value)}
        onCompositionStart={() => { composing.current = true; }}
        onCompositionEnd={() => { composing.current = false; }}
        onKeyDown={event => {
          if (event.key === "Enter" && !event.shiftKey && !composing.current && !event.nativeEvent.isComposing && event.keyCode !== 229) {
            event.preventDefault();
            event.currentTarget.form.requestSubmit();
          }
        }} />
      {reading && <p className="speech-note" role="status">正在读取附件…</p>}
      {attachment && <div className={photo ? "photo-risk" : "text-attachment"}>
        <div className="attachment">
          {photo ? <img src={photo.url} alt="本地照片预览" /> : <Icon name="file" />}
          <span title={attachment.name}>{attachment.name}</span>
          <button type="button" aria-label={photo ? "移除照片" : "移除文件"} className="plain-icon" onClick={clearAttachment}>
            <Icon name="close" />
          </button>
        </div>
        {photo && <div><p>{photoWarning}</p>
          <p>{canSendPhoto ? "发送后由 deepseek-flash 分析照片。" : "当前设置下，照片仅在本机显示。"}</p>
          {!canSendPhoto && flash && !urgent && reasoningEffort !== "none" && <button type="button" className="text-button" onClick={() => chooseModel(flash)}>
            {demo ? "用 Flash 开启真实会话" : "切换到 Flash 分析"}
          </button>}
          <button type="button" className="text-button" disabled={savingPhoto} onClick={async () => {
          setSavingPhoto(true);
          try { await savePhotoRiskCard(photo.url); }
          catch { setError("没能保存风险提示图，请重试。"); }
          finally { setSavingPhoto(false); }
          }}>保存风险提示图</button></div>}
        {documentFile && <details><summary>预览文件正文 · 随本轮消息处理</summary><pre>{documentFile.text}</pre></details>}
      </div>}
      <div className="compose-tools">
        <input ref={photoInput} type="file" id="photo" hidden accept="image/jpeg,image/png,image/webp" capture="environment" onChange={chooseFile} />
        <input ref={fileInput} type="file" id="attachment-file" hidden accept="image/jpeg,image/png,image/webp,.txt,.md,.csv,.json" onChange={chooseFile} />
        <button type="button" className="attachment-trigger" aria-label="添加附件" title="添加照片或文件" disabled={busy} onClick={() => fileInput.current.click()}>
          <Icon name="clip" /></button>
        <div className="ml-auto min-w-0">
          <ReasoningPicker value={urgent ? "none" : reasoningEffort} onChange={setReasoningEffort} disabled={urgent} />
          <ModelPicker models={models} selected={demo || urgent ? LOCAL : selected} onSelect={chooseModel} demo={demo} disabled={urgent} />
          <button type="submit" className="send" disabled={disabled} aria-label="发送"><Icon name="arrow-up" /></button>
        </div>
      </div>
    </form>
    <p className="notice" role="status">{status}</p>
    {problem && <p className="notice error" role="status">{problem}</p>}
  </div>;
}

function VisitCard({ current, busy, onEdit, onSave, onDelete }) {
  const [copy, setCopy] = useState("");
  const { card } = current;
  const draft = card.status === "draft";
  const values = current.draftEdits || card.visit_fields;
  return <div className="view-body"><article className="visit-card">
    <p className="card-kind">{card.is_demo ? "就诊信息 · 模拟案例" : "就诊信息"}</p>
    <h3 className="text-lg font-bold">{draft ? "核对就诊卡草稿" : "野生菌就诊信息"}</h3>
    <p className="assistant-note">{draft ? "未知信息可留空。保存后可在下次打开时恢复。" : "信息由用户提供，请医护人员核实。"}</p>
    {draft ? <form onSubmit={event => { event.preventDefault(); onSave(true, values); }}>
      {Object.entries(fields).map(([key, label]) => <label key={key}>{label}
        <input name={key} value={values[key]} disabled={busy} maxLength={200} placeholder="未提供"
          onChange={event => onEdit({ ...values, [key]: event.target.value })} />
      </label>)}
      <div className="card-actions">
        <button className="secondary" disabled={busy} type="button" onClick={() => onSave(false, values)}>保存草稿</button>
        <button className="primary" disabled={busy} type="submit">确认生成就诊卡</button>
        <button className="text-button" disabled={busy} type="button" onClick={onDelete}>删除就诊卡</button>
      </div>
    </form> : <>
      <dl>{Object.entries(fields).map(([key, label]) => <div key={key}><dt>{label}</dt><dd>{values[key] || "未提供"}</dd></div>)}</dl>
      <div className="card-actions">
        <button className="secondary" type="button" onClick={async () => {
          const text = [card.is_demo ? "【模拟案例】野生菌就诊信息" : "野生菌就诊信息", "信息由用户提供，请医护人员核实。",
            ...Object.entries(fields).map(([key, label]) => label + "：" + (values[key] || "未提供"))].join("\n");
          try { await navigator.clipboard.writeText(text); setCopy("已复制"); }
          catch { setCopy("剪贴板不可用，可选中卡片文字复制。"); }
        }}>复制就诊卡</button>
        <button className="text-button" disabled={busy} type="button" onClick={onDelete}>删除就诊卡</button>
        <span role="status" className="assistant-note">{copy}</span>
      </div>
    </>}
  </article></div>;
}

function Flow({ current, view, show, busy, onDraft }) {
  const { decision, messages, card, demo } = current;
  const received = messages.some(message => message.type === "user");
  const running = current.trace.findLast(event => event.state === "running");
  const canDraft = decision?.stage === "after" || decision?.should_interrupt;
  const urgent = Boolean(decision?.should_interrupt);
  const awaitingSymptoms = decision?.awaiting === "symptoms";
  const guideText = urgent ? "先联系急救或就医。就诊卡可以随后整理。"
    : running?.name === "sentinel_visit_card" ? "我正在帮你整理就诊信息。"
    : running?.name === "fact_extraction" ? "我正在梳理你刚说的情况。"
    : running?.name === "sentinel_vision" ? "我正在查看照片中的风险线索。"
    : running?.name === "mushroom_kb" ? "我正在查找本机知识库里的官方资料。"
    : busy ? "我正在核对安全规则，请稍等。" : "";
  const steps = [
    ["说说情况", "chat", received ? "已收到" : "等你说", received ? "done" : "active"],
    ["下一步", "pulse", urgent ? "马上行动" : busy ? "正在核对" : awaitingSymptoms ? "等待症状反馈"
      : decision?.awaiting === "consumption" ? "等待食用情况" : decision ? "行动提示已就绪" : "等消息",
      urgent ? "done" : busy ? "working" : decision?.awaiting ? "active" : decision ? "done" : "idle"],
    ["就诊卡", "file", card ? (card.status === "draft" ? "待核对" : "已生成") : canDraft ? "可整理" : "餐后可用",
      card?.status === "final" ? "done" : card || canDraft ? "active" : "idle"],
  ];
  return <aside className="context" aria-label="会话状态">
    <div className="panel activity">
      <header className="panel-header"><div className="panel-title"><span className="panel-mark"><Icon name="route" /></span><h2>本次流程</h2></div>
        {view !== "trace" && <button type="button" className="text-button" onClick={() => show("trace")}>运行记录<Icon name="arrow-right" /></button>}
      </header>
      <div id="activity-body" aria-live="polite"><ol className="flow">{steps.map(([label, icon, status, state]) =>
        <li key={label} data-state={state}><span className="flow-node"><Icon name={state === "done" ? "check" : icon} /></span>
          <span>{label}</span><span className="flow-status">{status}</span></li>)}</ol></div>
      <p className="local-engine"><Icon name="shield" />工作台开启时，断网也能做高危判断</p>
    </div>
    {guideText && <div className={"guide-feedback" + (urgent ? " guide-urgent" : "")}>
      <img src="/guide.jpg" alt="" />
      <div><strong>安全向导</strong><p>{guideText}</p></div>
    </div>}
    {!decision?.tier && <div className={"next panel " + (decision?.should_interrupt ? "urgent" : "")}>
      <div className="next-head"><Icon name="info" /><h2>{decision?.title || "安全提示"}</h2></div>
      <p>{decision?.body || "如食用野生菌后出现不适，请立即就医。"}</p>
      <div id="next-action">
        {decision?.should_interrupt && decision?.tier !== "SYMPTOM" && <Call120 demo={demo} label="120 急救" />}
        {card && view !== "cards" && <button type="button" className="text-button" onClick={() => show("cards")}>打开就诊卡</button>}
        {view !== "cards" && !card && canDraft && <button type="button" className="text-button" disabled={busy} onClick={onDraft}>整理就诊卡</button>}
        {!decision?.should_interrupt && !card && !canDraft && <a className="text-button" href={NOTICE} target="_blank" rel="noopener noreferrer">云南省卫生健康委预警通告 ↗</a>}
      </div>
    </div>}
  </aside>;
}

function App() {
  const [initial] = useState(() => storedCardId());
  const [cases, setCases] = useState(() => [newCase(null, initial || undefined)]);
  const [active, setActive] = useState(cases[0].id);
  const [view, setView] = useState("chat");
  const [chatState, setChatState] = useState("welcome");
  const [prompt, setPrompt] = useState("");
  const [attachment, setAttachment] = useState(null);
  const [reading, setReading] = useState(false);
  const [dragging, setDragging] = useState(false);
  const attachmentVersion = useRef(0);
  const transferringPhoto = useRef(null);
  const dragDepth = useRef(0);
  const [models, setModels] = useState([LOCAL]);
  const [provider, setProvider] = useState("local");
  const [reasoningEffort, setReasoningEffort] = useState("medium");
  const [busy, setBusy] = useState({});
  const [notices, setNotices] = useState({});
  const [restoring, setRestoring] = useState(Boolean(initial));
  const inFlight = useRef(new Set());
  const chat = useRef(null);
  const jump = useRef(false);
  const activeRef = useRef(active);
  const viewRef = useRef(view);
  const current = cases.find(item => item.id === active);
  const error = notices[active] || "";
  const blocked = restoring || Boolean(busy[active]);

  function update(id, fn) {
    setCases(items => items.map(item => item.id === id ? fn(item) : item));
  }

  function notice(id, text = "") {
    setNotices(items => ({ ...items, [id]: text }));
  }

  function show(next) {
    jump.current = true;
    viewRef.current = next;
    setView(next);
    if (next === view) focusPanel(next);
  }

  function focusPanel(next) {
    if (!jump.current) return;
    jump.current = false;
    const heading = document.getElementById(next + "-heading");
    heading?.focus({ preventScroll: true });
    if (next === "chat" && chatState === "welcome") {
      window.scrollTo(0, 0);
      return;
    }
    const panel = heading?.closest(".panel");
    if (panel) {
      const bounds = panel.getBoundingClientRect();
      if (bounds.top < 0 || bounds.bottom > innerHeight) panel.scrollIntoView({ block: "start" });
    }
  }

  function open(item, keepDraft = false) {
    if (!keepDraft) {
      clearAttachment();
      setPrompt("");
    } else if (reading) {
      attachmentVersion.current++;
      setReading(false);
    }
    activeRef.current = item.id;
    setActive(item.id);
    setChatState(item.title ? "chatting" : "welcome");
    jump.current = true;
    viewRef.current = "chat";
    setView("chat");
  }

  function start(guide = null, keepDraft = false, item = newCase(guide)) {
    setCases(items => [item, ...items.filter(previous => previous.title || previous.card || inFlight.current.has(previous.id))]);
    open(item, keepDraft);
    return item;
  }

  function chooseModel(model) {
    if (current.demo && model.location === "cloud") start(null, true);
    setProvider(model.id);
  }

  function clearAttachment() {
    attachmentVersion.current++;
    if (attachment?.url) URL.revokeObjectURL(attachment.url);
    setAttachment(null);
    setReading(false);
  }

  async function addAttachment(file) {
    const version = ++attachmentVersion.current;
    const id = activeRef.current;
    setReading(true);
    notice(id);
    let url;
    try {
      let next;
      if (/^image\/(jpeg|png|webp)$/.test(file.type) || /\.(jpe?g|png|webp)$/i.test(file.name)) {
        if (file.size > PHOTO_LIMIT) throw new Error("照片需小于 10 MB。");
        url = URL.createObjectURL(file);
        const image = new Image();
        image.src = url;
        try { await image.decode(); }
        catch { throw new Error("无法读取这张照片，请换一张。"); }
        if (version !== attachmentVersion.current) return;
        next = { kind: "photo", name: file.name, url, upload: await compressPhoto(image) };
      } else if (TEXT_FILE_TYPES.test(file.name)) {
        if (file.size > TEXT_LIMIT * 4 + 3) throw new Error(`文件正文最多 ${TEXT_LIMIT} 字，请先缩短文件。`);
        let text;
        try { text = new TextDecoder("utf-8", { fatal: true }).decode(await file.arrayBuffer()).trim(); }
        catch { throw new Error("请将文件保存为 UTF-8 文本后再添加。"); }
        if (!text || text.includes("\0")) throw new Error("这份文件没有可读取的文本。");
        if (text.length > TEXT_LIMIT) throw new Error(`文件正文最多 ${TEXT_LIMIT} 字，请先缩短文件。`);
        next = { kind: "text", name: file.name, text };
      } else {
        throw new Error("支持 JPG、PNG、WebP 照片和 TXT、MD、CSV、JSON 文本文件。");
      }
      if (version !== attachmentVersion.current) return;
      if (attachment?.url) URL.revokeObjectURL(attachment.url);
      setAttachment(next);
      url = undefined;
    } catch (error) {
      if (version === attachmentVersion.current) notice(id, error.message || "无法添加这份附件。");
    } finally {
      if (url) URL.revokeObjectURL(url);
      if (version === attachmentVersion.current) setReading(false);
    }
  }

  useEffect(() => {
    const preventNavigation = event => { if (hasDraggedFiles(event)) event.preventDefault(); };
    const resetDrag = () => { dragDepth.current = 0; setDragging(false); };
    window.addEventListener("dragover", preventNavigation);
    window.addEventListener("drop", preventNavigation);
    window.addEventListener("drop", resetDrag);
    window.addEventListener("dragend", resetDrag);
    return () => {
      window.removeEventListener("dragover", preventNavigation);
      window.removeEventListener("drop", preventNavigation);
      window.removeEventListener("drop", resetDrag);
      window.removeEventListener("dragend", resetDrag);
    };
  }, []);

  useEffect(() => {
    const controller = new AbortController();
    request("/api/models", { signal: controller.signal }).then(response => response.json()).then(setModels)
      .catch(() => {});
    if (initial) {
      request(cardPath(initial), { signal: controller.signal }).then(response => response.json()).then(card => {
        if (card) update(initial, item => ({ ...item, card, demo: card.is_demo, title: "已恢复的就诊卡" }));
        else if (storedCardId() === initial) rememberCard(null);
      }).catch(() => notice(initial, "暂时无法恢复本机就诊卡，请刷新重试。")).finally(() => setRestoring(false));
    }
    return () => controller.abort();
  }, [initial]);

  useLayoutEffect(() => { focusPanel(view); }, [active, view, chatState]);
  useLayoutEffect(() => {
    const log = chat.current;
    if (view === "chat" && log) log.scrollTop = log.scrollHeight;
  }, [active, view, current.messages]);

  async function run(item, body, attachment) {
    const id = item.id;
    if (inFlight.current.has(id)) return;
    inFlight.current.add(id);
    setBusy(items => ({ ...items, [id]: true }));
    notice(id);
    const messageId = crypto.randomUUID();
    if (body.action !== "draft") {
      if (activeRef.current === id) {
        if (chatState === "welcome") jump.current = true;
        setChatState("chatting");
      }
      update(id, state => ({
        ...state,
        demo: state.demo || body.action === "sample" || DEMO_MARKER.test(body.text || ""),
        userTitle: state.userTitle || firstUsefulSentence(body.text),
        title: state.title || (body.sample ? demos.find(([id]) => id === body.sample)[2] : body.text ? "安全对话" : "照片风险评估"),
        modelRoute: null,
        messages: body.text || attachment ? [...state.messages, {
          id: messageId, type: "user", text: body.text, photo: attachment?.url, filename: attachment?.kind === "text" ? attachment.name : undefined,
        }] : state.messages,
      }));
    }
    let assistant = 0;
    let toolCount = 0;
    let hasAction = false;
    let visionReceived = false;
    try {
      await streamTurn({ case_id: id, ...body }, (type, data) => {
        if (type === "reasoning") {
          const scope = data.scope === "vision" ? "vision" : "text";
          const now = performance.now();
          update(id, state => {
            const turn = state.reasoning[messageId] || {};
            const previous = turn[scope];
            return { ...state, reasoning: { ...state.reasoning, [messageId]: { ...turn, [scope]: {
              text: (previous?.text || "") + data.text, startedAt: previous?.startedAt ?? now, lastAt: now, finished: false,
            } } }, messages: scope === "vision" && !previous ? [...state.messages, {
              id: messageId + "-vision_result", turnId: messageId, type: "vision_result", data: null, photo: attachment?.url,
            }] : state.messages };
          });
          return;
        }
        if (type === "reasoning_done") {
          update(id, state => {
            const turn = state.reasoning[messageId];
            const phase = turn?.[data.scope];
            return phase ? { ...state, reasoning: { ...state.reasoning, [messageId]: { ...turn, [data.scope]: {
              ...phase, finished: true,
            } } } } : state;
          });
          return;
        }
        if (type === "model_route") {
          update(id, state => ({ ...state, modelRoute: data }));
          return;
        }
        if (type === "vision_result" || type === "kb_evidence" || type === "assistant_report") {
          if (type === "vision_result") visionReceived = true;
          const result = { id: messageId + "-" + type, turnId: messageId, type, data, photo: attachment?.url };
          update(id, state => ({ ...state, messages: state.messages.some(message => message.id === result.id)
            ? state.messages.map(message => message.id === result.id ? result : message)
            : [...state.messages, result] }));
          return;
        }
        if (type === "draft" || type === "visit") {
          rememberCard(id);
          update(id, state => ({ ...state, card: data, demo: state.demo || data.is_demo }));
          if (activeRef.current === id && viewRef.current === "chat" && body.action === "draft") show("cards");
          return;
        }
        if (type === "tool") {
          const eventId = messageId + "-tool-" + toolCount++;
          update(id, state => {
            const pending = state.trace.findIndex(event => event.name === data.name && event.state === "running");
            const key = pending >= 0 ? state.trace[pending].id : eventId;
            const event = { ...data, id: key, type };
            const replace = entries => pending >= 0
              ? entries.map(previous => previous.id === key ? event : previous)
              : [...entries, event];
            return { ...state, trace: replace(state.trace),
              messages: data.trace_only ? state.messages.filter(previous => previous.id !== key) : replace(state.messages) };
          });
          if (data.trace_only) notice(id, "请在运行记录中查看需要补充的信息。");
          return;
        }
        if (type === "turn_record") {
          const event = { id: messageId + "-record", name: "本轮记录", state: "done",
            detail: `${data.elapsed_ms} ms`, record: data };
          update(id, state => ({ ...state, trace: [...state.trace, event] }));
          return;
        }
        if (type === "assistant_delta" && !hasAction) {
          const key = messageId + "-assistant";
          assistant++;
          const first = assistant === 1;
          update(id, state => ({ ...state, messages: first
            ? [...state.messages, { id: key, type: "assistant", text: data.text }]
            : state.messages.map(message => message.id === key ? { ...message, text: message.text + data.text } : message) }));
          return;
        }
        if (type === "status") {
          notice(id, data.text);
          if (data.vision_error) update(id, state => {
            const index = state.trace.findLastIndex(event => event.name === "sentinel_vision" && event.state === "failed");
            return { ...state, trace: state.trace.map((event, i) => i === index ? { ...event, diagnostic: data.vision_error } : event) };
          });
        }
        if (type === "input") update(id, state => ({
          ...state, userTitle: state.userTitle || firstUsefulSentence(data.text),
          messages: [...state.messages, { ...data, type: "user", id: messageId + "-input" }],
        }));
        if (type === "action" || type === "action_card") {
          hasAction = true;
          update(id, state => ({
            ...state, decision: data, demo: state.demo || Boolean(data.is_demo),
            messages: [...state.messages.filter(message => message.id !== messageId + "-assistant"),
              { ...data, type: "action", id: messageId + "-action", turnId: messageId }],
          }));
        }
      });
    } catch (error) {
      notice(id, error.message);
    } finally {
      inFlight.current.delete(id);
      setBusy(items => ({ ...items, [id]: false }));
      update(id, state => {
        const stopped = event => event.state === "running" ? { ...event, state: "failed", detail: "处理已中断" } : event;
        const turn = state.reasoning[messageId];
        const reasoning = turn ? { ...state.reasoning, [messageId]: Object.fromEntries(
          Object.entries(turn).map(([scope, phase]) => [scope, { ...phase, finished: true }]),
        ) } : state.reasoning;
        return { ...state, reasoning, trace: state.trace.map(stopped), messages: state.messages
          .filter(message => message.id !== messageId + "-vision_result" || message.data).map(stopped) };
      });
    }
    return visionReceived;
  }

  async function sendIsolatedPhoto(item, photo, effort) {
    if (inFlight.current.has(item.id)) return;
    update(item.id, state => ({ ...state, retryPhoto: null }));
    const sent = await run(item, {
      action: "message", model_provider: "deepseek_flash", reasoning_effort: effort, has_photo: true, photo: photo.upload,
    }, photo);
    if (!sent) update(item.id, state => ({ ...state, retryPhoto: { photo, effort } }));
  }

  function transferPhoto() {
    if (!urgent || !visionProvider || blocked || reading || activeRef.current !== current.id ||
      attachment?.kind !== "photo" || transferringPhoto.current === attachment.url) return;
    const photo = attachment;
    transferringPhoto.current = photo.url;
    const item = { ...newCase(), title: "照片识别" };
    const effort = reasoningEffort === "none" ? "medium" : reasoningEffort;
    flushSync(() => {
      start(null, true, item);
      setProvider(visionProvider.id);
      setReasoningEffort(effort);
      setPrompt("");
      setAttachment(null);
    });
    sendIsolatedPhoto(item, photo, effort);
  }

  async function writeCard(method, confirm = false, values) {
    const id = current.id;
    if (inFlight.current.has(id)) return;
    inFlight.current.add(id);
    setBusy(items => ({ ...items, [id]: true }));
    notice(id);
    try {
      const response = await request(cardPath(id) + (confirm ? "/confirm" : ""), {
        method, body: values ? JSON.stringify(values) : undefined,
      });
      const card = method === "DELETE" ? null : await response.json();
      if (card) rememberCard(id);
      else if (storedCardId() === id) rememberCard(null);
      update(id, item => ({ ...item, card, draftEdits: null, trace: confirm
        ? [...item.trace, { id: crypto.randomUUID(), name: "sentinel_visit_card", state: "done", detail: "已生成正式就诊卡" }]
        : item.trace }));
      notice(id, confirm ? "就诊卡已生成。" : card ? "草稿已保存到本机。" : "已删除本机就诊卡。");
    } catch (error) {
      notice(id, error.message);
    } finally {
      inFlight.current.delete(id);
      setBusy(items => ({ ...items, [id]: false }));
    }
  }

  const sample = mode => run(start(), { action: "sample", sample: mode, model_provider: "local" });
  const draft = () => run(current, { action: "draft", model_provider: "local" });
  const cardLabel = current.card ? (current.card.status === "draft" ? "待核对" : "已生成") : "";
  const chatDetail = current.decision?.stage === "after" || current.guide === "after" ? "餐后求助"
    : current.decision?.stage === "before" || current.guide === "before" ? "餐前风险" : "描述来源、食用情况或餐后不适";
  const selected = models.find(model => model.id === provider) || LOCAL;
  const urgent = Boolean(current.decision?.should_interrupt);
  const visionProvider = models.find(model => model.id === "deepseek_flash" && model.accepts_photo);
  const localOnly = current.demo || urgent;
  const modelEnabled = !localOnly && reasoningEffort !== "none";
  const canSendPhoto = modelEnabled && Boolean(selected.accepts_photo);
  const text = [prompt.trim(), attachment?.kind === "text" ? attachment.text : ""].filter(Boolean).join("\n\n");
  const latestAction = current.messages.findLast(event => event.type === "action");
  const photoReplies = new Map(current.messages.filter(message => message.type === "vision_result").map(message => [message.turnId, message]));
  const actionTurns = new Set(current.messages.filter(message => message.type === "action").map(message => message.turnId));
  const pendingTextThinking = Object.entries(current.reasoning).findLast(([turnId, reasoning]) => reasoning.text && !actionTurns.has(turnId));
  const welcome = chatState === "welcome";
  const chatting = view === "chat" && !welcome;
  return <div className={"shell" + (chatting ? " shell-chatting" : "")}>
    {urgent && !reading && attachment?.kind === "photo" && <PhotoTransferDialog photo={attachment}
      available={Boolean(visionProvider) && !blocked} onCancel={clearAttachment} onConfirm={transferPhoto} />}
    <aside className="sidebar" aria-label="工作台导航">
      <div className="brand"><span className="brand-mark"><Icon name="mushroom" /></span><div><b>菌子哨兵</b><small>MUSHROOM SENTINEL</small></div></div>
      <button className="new" type="button" onClick={() => start()}><Icon name="plus" />新建会话</button>
      <nav aria-label="主要功能"><p className="section-label">工作台</p>
        {Object.entries(views).map(([id, [title, icon]]) => <button key={id} type="button" className="nav-item"
          aria-current={view === id ? "page" : undefined} onClick={() => id === "chat" ? start() : show(id)}><Icon name={icon} /><span>{title}</span>
          {id === "cards" && cardLabel && <span className="nav-count">{cardLabel}</span>}</button>)}
      </nav>
      <div className="recent"><p className="section-label">本次运行的会话</p><div id="history">
        {cases.some(item => item.title) ? cases.filter(item => item.title).map(item => {
          const title = (item.demo ? "【模拟】" : "") + (item.userTitle || item.title);
          return <button key={item.id} className="history-item" type="button" title={title}
            aria-current={active === item.id || undefined} onClick={() => open(item)}>
            <span className="history-item-label">{title}</span>
          </button>;
        }) : <p className="empty">暂无会话</p>}
      </div></div>
      <div className="sidebar-footer"><Icon name="lock" /><span><b>本地工作台</b><small>就诊卡可在本机恢复</small></span></div>
    </aside>
    <main className="workspace" onDragEnter={event => {
      if (view !== "chat" || !hasDraggedFiles(event)) return;
      event.preventDefault();
      if (dragDepth.current++ === 0) setDragging(true);
    }} onDragOver={event => {
      if (view !== "chat" || !hasDraggedFiles(event)) return;
      event.preventDefault();
      event.dataTransfer.dropEffect = blocked ? "none" : "copy";
    }} onDragLeave={event => {
      if (!hasDraggedFiles(event) && dragDepth.current === 0) return;
      dragDepth.current = Math.max(0, dragDepth.current - 1);
      if (!dragDepth.current) setDragging(false);
    }} onDrop={event => {
      if (!event.dataTransfer.files.length) return;
      event.preventDefault();
      dragDepth.current = 0;
      setDragging(false);
      if (view !== "chat" || blocked) return;
      if (event.dataTransfer.files.length > 1) notice(active, "每轮可添加一份附件，请单独拖入。");
      else addAttachment(event.dataTransfer.files[0]);
    }}>
      <header className="topbar"><div className="breadcrumbs"><span>家庭安全工作台</span><span aria-hidden="true">/</span><b>{views[view][0]}</b></div>
        <div className="top-actions"><span className="status"><span />{current.demo ? "本地演示" : urgent ? "本地急救"
          : current.modelRoute?.mode === "model" ? current.modelRoute.label : current.modelRoute ? "本轮使用本地规则"
          : !localOnly && reasoningEffort !== "none" && selected.location === "cloud" ? "已选云端模型" : "本地运行"}</span>
          <Call120 key={current.id} demo={current.demo} className={"top-call" + (urgent ? " top-call-urgent" : "")} label="120 急救" /></div>
      </header>
      {urgent && !current.decision.tier && <UrgentAlert key={current.id} action={current.decision} demo={current.demo} />}
      <div className={"studio-stage" + (chatting ? " studio-chatting" : "")}>
        {view === "chat" && welcome && <section className="hero view-enter" aria-labelledby="hero-heading">
          <img src="/guide.jpg" alt="云南山林中的虚拟安全向导" fetchPriority="high" />
          <div className="hero-copy">
            <p className="hero-label"><Icon name="spark" />云南 · 野生菌院前安全官</p>
            <h1 id="hero-heading">吃菌前看风险<br />不适时找下一步</h1>
          </div>
          <div className="guide-badge"><Icon name="spark" />虚拟安全向导</div>
        </section>}
        <div className="work-grid">
          {view === "chat" && <section className="view panel chat-view harness-chat" aria-labelledby="chat-heading">
            {dragging && <div className="chat-drop-hint" role="status"><span><Icon name="clip" />{blocked ? "请等当前消息处理完成" : "松开以添加照片或文件"}</span></div>}
            {!welcome && <PanelHeader view="chat" detail={chatDetail}>
              <div className="chat-header-actions">
                {current.demo && <span className="session-badge">模拟案例</span>}
                <button className="chat-home" type="button" onClick={() => start()}>← 返回主页</button>
              </div>
            </PanelHeader>}
            <div className="chat-scroll" ref={chat} tabIndex={current.messages.length ? 0 : undefined} aria-label="对话内容">
              {welcome ? <ChatWelcome onStart={start} onSample={sample} /> :
                !current.messages.length && current.guide && <div className="guided-question view-enter">
                <span className="harness-symbol"><Icon name={current.guide === "after" ? "pulse" : "leaf"} /></span>
                <h3>{guides[current.guide][0]}</h3>
                <div className="quick-examples">
                  {guides[current.guide][1].map(([label, text]) => <button type="button" disabled={blocked} key={label}
                    onClick={() => run(current, { action: "message", text, model_provider: modelEnabled ? selected.id : "local", reasoning_effort: reasoningEffort })}>{label}</button>)}
                </div>
              </div>}
              {!welcome && <div className="messages" role="log" aria-label="会话消息" aria-live="polite">
                {current.messages.map(message => {
                  if (message.type === "user" && !message.text && !message.filename && photoReplies.has(message.id)) return null;
                  if (message.type === "user") return <div className="user" key={message.id}>
                    {message.filename && <div className="message-filename"><Icon name="file" />{message.filename}</div>}
                    {message.text}{message.photo && !photoReplies.has(message.id) && <img src={message.photo} alt="本地照片附件" />}</div>;
                  if (message.type === "assistant") return <p className="assistant-bubble" key={message.id}>{message.text}</p>;
                  if (message.type === "vision_result") return <MarkdownMessage key={message.id} report={message.data}
                    photo={message.photo} reasoning={current.reasoning[message.turnId]?.vision} />;
                  if (message.type === "kb_evidence") return <KbEvidenceCard key={message.id} report={message.data} />;
                  if (message.type === "assistant_report") return <AssistantReport key={message.id} report={message.data} />;
                  if (message.type === "action") return <React.Fragment key={message.id}>
                    {current.reasoning[message.turnId]?.text && !photoReplies.has(message.turnId) &&
                      <ThinkingPanel reasoning={current.reasoning[message.turnId].text} />}
                    {message.local_intercept && <p className="turn-safety-note"><Icon name="pulse" />触发本地紧急规则，本轮已跳过云端请求。</p>}
                    {!(!message.tier && photoReplies.get(message.turnId)?.data && ["withhold", "clarify"].includes(message.code)) && <ActionCard action={message} demo={current.demo} canDraft={message === latestAction && (message.stage === "after" || message.should_interrupt)}
                      card={current.card} busy={blocked} onDraft={draft} onOpen={() => show("cards")}
                      onClarify={message === latestAction ? text => run(current, { action: "message", text, model_provider: "local" }) : undefined} />}
                  </React.Fragment>;
                  return <div key={message.id} className="tool-event" data-state={message.state}><Icon name={message.state === "done" ? "check" : "activity"} />
                    <span>{tools[message.name]} · {message.detail}</span></div>;
                })}
                {pendingTextThinking && <ThinkingPanel key={pendingTextThinking[0]} reasoning={pendingTextThinking[1].text} />}
                {current.retryPhoto && !urgent && <button type="button" className="secondary justify-self-start" disabled={blocked || !visionProvider}
                  onClick={() => sendIsolatedPhoto(current, current.retryPhoto.photo, current.retryPhoto.effort)}>重试照片分析</button>}
                {current.card && <button type="button" className="secondary justify-self-start" onClick={() => show("cards")}>查看就诊卡 · {cardLabel}</button>}
              </div>}
            </div>
            <Composer key={active} prompt={prompt} setPrompt={setPrompt} attachment={attachment} addAttachment={addAttachment}
              clearAttachment={clearAttachment} reading={reading} dragging={dragging} textTooLong={text.length > TEXT_LIMIT}
              models={models} selected={selected} chooseModel={chooseModel} busy={blocked} error={error} setError={text => notice(active, text)}
              demo={current.demo} urgent={urgent} canSendPhoto={canSendPhoto} reasoningEffort={reasoningEffort} setReasoningEffort={setReasoningEffort} modelRoute={current.modelRoute}
              onSend={() => {
                const photo = attachment?.kind === "photo" ? attachment : null;
                run(current, {
                  action: "message", text, model_provider: modelEnabled ? selected.id : "local",
                  reasoning_effort: reasoningEffort,
                  ...(photo ? (canSendPhoto ? { has_photo: true, photo: photo.upload } : { has_photo: true }) : {}),
                }, attachment);
                setPrompt("");
                setAttachment(null);
              }} />
          </section>}
          {view === "cases" && <section className="view detail-panel scenario-panel panel" aria-labelledby="cases-heading">
            <PanelHeader view="cases" detail="使用模拟信息体验完整流程" />
            <div className="detail-body example-list">{demos.map(([id, icon, title, detail]) => <button key={id} className={"entry " + (id === "after" ? "entry-after" : "")}
              type="button" onClick={() => sample(id)}><span className="entry-icon"><Icon name={icon} /></span><span><b>{title}</b><small>{detail}</small></span><Icon name="arrow-right" /></button>)}</div>
          </section>}
          {view === "cards" && <section className="view detail-panel panel" aria-labelledby="cards-heading">
            <PanelHeader view="cards" detail={cardLabel || "就诊信息整理"}>
              <button className="chat-home" type="button" onClick={() => show("chat")}>← 返回对话</button>
            </PanelHeader>
            {restoring ? <p className="detail-body detail-muted" role="status">正在恢复本机就诊卡…</p>
              : current.card ? <VisitCard key={active} current={current}
                busy={blocked} onEdit={values => update(active, item => ({ ...item, draftEdits: values }))}
                onSave={(confirm, values) => writeCard(confirm ? "POST" : "PUT", confirm, values)}
                onDelete={() => { if (window.confirm("删除这张本机就诊卡？")) writeCard("DELETE"); }} />
              : <VisitCardEmpty canDraft={current.decision?.stage === "after"} busy={blocked} onDraft={draft} onSample={() => sample("after")} />}
            {error && <p className="card-notice" role="status">{error}</p>}
            <footer className="detail-footer"><Icon name="lock" />就诊卡保存在本机</footer>
          </section>}
          {view === "trace" && <section className="view detail-panel panel" aria-labelledby="trace-heading">
            <PanelHeader view="trace" detail={current.trace.length ? "本次会话的工具调用" : "查看规则与工具的执行过程"}>
              <button className="chat-home" type="button" onClick={() => show("chat")}>← 返回对话</button>
            </PanelHeader>
            <RunHistory events={current.trace} onSample={() => sample("after")} />
            <footer className="detail-footer"><Icon name="info" />运行记录仅保留在本次工作台运行期间</footer>
          </section>}
          <Flow current={current} view={view} show={show} busy={blocked} onDraft={draft} />
        </div>
      </div>
    </main>
  </div>;
}

createRoot(document.getElementById("root")).render(<App />);
