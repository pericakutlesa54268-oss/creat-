"""Source groups, verification budgets and citation numbering for public search."""

import asyncio
import re
from datetime import date
from difflib import SequenceMatcher
from time import monotonic
from urllib.parse import urlsplit

import httpx

from tools import canonical_source_url

GRADES = ("official", "authority", "general", "unverified")
GOV = {"gov.cn", "weather.com.cn", "yncdc.cn", "chinacdc.cn"}
MEDIA = {"cctv.com", "cntv.cn", "cnr.cn", "gmw.cn", "xinhuanet.com", "news.cn", "people.com.cn", "yndaily.cn", "yunnandaily.com"}
PLATFORMS = {"douyin.com", "weixin.qq.com", "weibo.com", "toutiao.com", "xiaohongshu.com", "bilibili.com", "zhihu.com", "baijiahao.baidu.com"}
UNKNOWN_DATE = "日期未标注"
QUARANTINED = {
    "https://ynswsjkw.yn.gov.cn/html/2026/gongshigonggao_0515/4024918.html",
    "https://ynswsjkw.yn.gov.cn/html/2026/xuanchuankejiao_0526/4024979.html",
}
ERROR_PAGE = re.compile(r"^\W*(?:(?:404|403|Access Denied|Not Found)\b|页面不存在|访问受限)", re.I)


def site_domain(host):
    labels = host.split(".")
    suffix = ".".join(labels[-2:])
    return ".".join(labels[-3:]) if suffix in {"gov.cn", "edu.cn", "com.cn", "org.cn", "co.uk"} else suffix


def grade_for(host, site):
    domain = site_domain(host)
    if any(host == name or host.endswith("." + name) for name in PLATFORMS) or re.search(r"自媒体|个人博客|百家号|头条号|聚合|公众号", site):
        return "unverified"
    if domain in GOV or host.endswith((".gov.cn", ".gov")):
        return "official"
    if domain in MEDIA or (domain == "yunnan.cn" and site in {"云南日报", "云南日报社"}):
        return "authority"
    return "general" if host and site and site not in {host, domain} else "unverified"


def normalize_title(title):
    title = re.sub(r"^(?:转发|转载|最新消息|官方通报|快讯)[：:｜| ]+", "", title)
    return re.sub(r"\W", "", title).casefold()


def parse_results(batches):
    sources = []
    seen = set()
    for rank in range(max(map(len, batches), default=0)):
        for batch in batches:
            if rank >= len(batch) or not isinstance(row := batch[rank], dict):
                continue
            title = str(row.get("title") or "").strip()[:200]
            raw_url = row.get("url")
            url_key = canonical_source_url(raw_url)
            if url_key and url_key.split("?", 1)[0] in QUARANTINED:
                continue
            try:
                parsed = urlsplit(raw_url) if isinstance(raw_url, str) else None
                host = parsed.hostname if parsed else ""
            except ValueError:
                host = ""
            site = str(row.get("site_name") or site_domain(host or "")).strip()[:120]
            day = str(row.get("date") or "")[:10]
            try:
                day = date.fromisoformat(day).isoformat()
            except ValueError:
                day = ""
            key = url_key or (title, site, day)
            if not title or key in seen:
                continue
            seen.add(key)
            sources.append({
                "id": len(sources) + 1, "title": title, "url": raw_url if url_key else None,
                "canonical": url_key, "site": site or "机构未标注", "domain": site_domain(host or "") or site,
                "date": day, "grade": grade_for(host or "", site), "topic": normalize_title(str(row.get("topic") or title)),
                "excerpt": str(row.get("summary") or row.get("snippet") or "").strip()[:800],
                "original": canonical_source_url(row.get("original_url")),
                "verification": "unchecked" if url_key else "invalid", "elapsed_ms": 0,
            })
    return sources


def preferred(rows):
    return sorted(sorted(rows, key=lambda row: row["date"], reverse=True), key=lambda row: GRADES.index(row["grade"]))


def same_topic(a, b):
    return bool(a["topic"] and (
        a["topic"] == b["topic"]
        or a["date"] and a["date"] == b["date"] and min(len(a["topic"]), len(b["topic"])) >= 12
        and SequenceMatcher(None, a["topic"], b["topic"], autojunk=False).ratio() >= .86
    ))


def group_sources(sources):
    original_rows = {row["canonical"]: row for row in sources if row["canonical"]}
    copies = {}
    for row in sources:
        parent = original_rows.get(row["original"])
        if parent is None:
            attribution = re.search(r"(?:明确转载自|转载自|转自)[：:\s]*([^，。；;\n]{3,24})", row["excerpt"][:250])
            if attribution:
                publishers = [candidate for candidate in sources if candidate["domain"] != row["domain"]
                              and candidate["site"] == attribution[1].strip() and same_topic(candidate, row)]
                if len(publishers) == 1:
                    parent = publishers[0]
        if parent and parent is not row and not parent["original"]:
            copies.setdefault(parent["id"], []).append(row)
    copy_ids = {row["id"] for rows in copies.values() for row in rows}
    reps = []
    for row in sources:
        if row["id"] in copy_ids:
            continue
        members = [row, *copies.get(row["id"], [])]
        rep = preferred(members)[0]
        rep["reprints"] = len(members) - 1
        for member in members:
            member["representative_id"] = rep["id"]
        reps.append(rep)

    events = []
    for row in preferred(reps):
        event = next((items for items in events if items[0]["domain"] == row["domain"]
                      and row["date"] and items[0]["date"] == row["date"] and same_topic(items[0], row)), None)
        if event is None:
            event = []
            events.append(event)
        event.append(row)
        row["event_id"] = f"event-{events.index(event) + 1}"
    for row in sources:
        if "event_id" not in row:
            row["event_id"] = next(rep["event_id"] for rep in reps if rep["id"] == row["representative_id"])

    site_counts, grade_counts = {}, {}
    visible = []
    for event in events:
        row = event[0]
        domain, grade = row["domain"], row["grade"]
        if site_counts.get(domain, 0) >= 2 or grade_counts.get(grade, 0) >= 5:
            continue
        site_counts[domain] = site_counts.get(domain, 0) + 1
        grade_counts[grade] = grade_counts.get(grade, 0) + 1
        visible.append(event)
    truncated = len(visible) > 15
    if truncated:
        visible = visible[:5]

    groups = []
    for event in visible:
        row = event[0]
        group = next((items for items in groups if items[0][0]["domain"] != row["domain"]
                      and same_topic(items[0][0], row)), None)
        if group is None:
            group = []
            groups.append(group)
        group.append(event)
    return events, groups, len({row["domain"] for row in reps}), truncated


def entry(row):
    item = {"title": row["title"][:30], "site": row["site"], "date": row["date"] or UNKNOWN_DATE,
            "grade": row["grade"], "reprints": row.get("reprints", 0),
            "status": row["verification"], "event_id": row["event_id"]}
    if row.get("number"):
        item.update(number=row["number"], source_url=row["url"], excerpt=row["excerpt"][:250])
    if row["verification"] in {"failed", "invalid"}:
        item.pop("date")
    return item


class LinkChecks:
    def __init__(self):
        self.cache = {}

    async def verify(self, client, endpoint, row):
        start = monotonic()
        key = row["canonical"]
        cached = self.cache.get(key)
        if cached and cached[0] > start:
            status = cached[1]
        else:
            status = "failed"
            try:
                response = await client.post(endpoint, json={"url": row["url"]}, timeout=6)
                response.raise_for_status()
                payload = response.json()
                content = payload.get("content")
                title = payload.get("title", "")
                if (isinstance(content, str) and content.strip() and not ERROR_PAGE.search(str(title))
                    and not ERROR_PAGE.search(content)):
                    status = "passed"
            except (httpx.HTTPError, ValueError, AttributeError):
                pass
            if len(self.cache) >= 2048:
                self.cache.pop(next(iter(self.cache)))
            self.cache[key] = (monotonic() + 86400, status)
        row["verification"] = status
        row["elapsed_ms"] = round((monotonic() - start) * 1000)

    async def apply(self, client, endpoint, groups):
        candidates = preferred([event[0] for group in groups for event in group
                                if event[0]["grade"] != "unverified" and event[0]["canonical"]])[:5]
        await asyncio.gather(*(self.verify(client, endpoint, row) for row in candidates))
        for number, row in enumerate((row for row in candidates if row["verification"] == "passed"), 1):
            row["number"] = number


def display_groups(groups):
    output = []
    for group in groups:
        items = [{"primary": entry(event[0]), "similar": [entry(row) for row in event[1:]]} for event in group]
        output.append({"grade": group[0][0]["grade"], "events": items})
    return output
