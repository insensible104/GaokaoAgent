"""Live Tavily web search, HTML/PyMuPDF charter extraction, and hybrid Gaokao EvidenceConnector."""

from __future__ import annotations

import html
import os
import re
from typing import Any
from urllib.parse import urlparse

import fitz
import httpx

from gaokao_v2.core.fact_compiler import compile_and_resolve_facts
from gaokao_v2.core.protocols import SearchClient
from gaokao_v2.core.schemas import EvidenceCard, EvidenceGap, WebSearchHit
from gaokao_v2.domains.gaokao.evidence_store import LocalCuratedEvidenceConnector

OFFICIAL_HARD_DOMAINS = ["edu.cn", "gov.cn", "chsi.com.cn", "eeagd.edu.cn", "eol.cn", "gaokao.cn"]
MARKETING_EXCLUDE_DOMAINS = ["sohu.com", "m.zhaosheng.com", "zhaosheng.com", "baijiahao.baidu.com"]

DEFAULT_CHARTER_KEYWORDS = [
    "招生章程",
    "体检",
    "色盲",
    "色弱",
    "单科",
    "外语",
    "英语",
    "学费",
    "校区",
    "转专业",
    "调剂",
    "保研",
]


def _host_matches(host: str, domains: tuple[str, ...]) -> bool:
    return any(host == d or host.endswith(f".{d}") for d in domains)


def _classify_source_tier(url: str) -> str:
    host = urlparse(url).netloc.lower().split(":")[0]
    if _host_matches(host, ("edu.cn", "gov.cn", "edu", "gov")):
        return "official_edu"
    if _host_matches(host, ("gaokao.cn", "eol.cn", "chsi.com.cn", "eeagd.edu.cn")):
        return "semi_official"
    if _host_matches(
        host,
        (
            "zhihu.com",
            "weixin.qq.com",
            "bilibili.com",
            "xiaohongshu.com",
            "tieba.baidu.com",
            "sohu.com",
            "163.com",
            "sina.com.cn",
            "baijiahao.baidu.com",
            "zhaosheng.com",
        ),
    ):
        return "social_media"
    return "web_search"


def _extract_relevant_snippets(full_text: str, keywords: list[str], max_chars: int = 2000) -> str:
    clean_lines = [re.sub(r"[ \t]+", " ", ln).strip() for ln in full_text.splitlines()]
    clean_lines = [ln for ln in clean_lines if len(ln) >= 10]
    if not clean_lines:
        return ""
    matched = [ln for ln in clean_lines if any(k in ln for k in keywords)]
    chosen = matched[:14] if matched else clean_lines[:10]
    joined = "\n".join(chosen)
    return joined[:max_chars]


class TavilyWebSearchClient:
    """Real Tavily search + lightweight HTML/PyMuPDF Markdown & table charter extractor."""

    provider_name = "tavily"

    def __init__(self, *, api_key: str | None = None, timeout_seconds: float = 14.0) -> None:
        self._explicit_key = api_key
        self.timeout_seconds = timeout_seconds

    def _api_key(self) -> str:
        return (self._explicit_key if self._explicit_key is not None else os.getenv("TAVILY_API_KEY", "")).strip()

    def is_configured(self) -> bool:
        return bool(self._api_key())

    def search(
        self,
        query: str,
        *,
        max_results: int = 4,
        search_depth: str = "basic",
        include_domains: list[str] | None = None,
        exclude_domains: list[str] | None = None,
    ) -> list[WebSearchHit]:
        key = self._api_key()
        if not key:
            return []
        payload: dict[str, Any] = {
            "api_key": key,
            "query": query,
            "max_results": max_results,
            "search_depth": search_depth,
        }
        if include_domains:
            payload["include_domains"] = list(include_domains)
        if exclude_domains:
            payload["exclude_domains"] = list(exclude_domains)
        try:
            resp = httpx.post(
                "https://api.tavily.com/search",
                json=payload,
                timeout=self.timeout_seconds,
            )
            resp.raise_for_status()
            data = resp.json()
            hits: list[WebSearchHit] = []
            for item in data.get("results", []):
                url = str(item.get("url") or "").strip()
                if not url:
                    continue
                hits.append(
                    WebSearchHit(
                        title=str(item.get("title") or "公开检索结果").strip(),
                        url=url,
                        snippet=str(item.get("content") or "").strip()[:500],
                        score=float(item.get("score") or 0.0),
                        source_tier=_classify_source_tier(url),  # type: ignore[arg-type]
                    )
                )
            return hits
        except Exception:
            return []

    def fetch_document(
        self,
        url: str,
        *,
        keywords: list[str] | None = None,
    ) -> str:
        if not url.startswith(("http://", "https://")):
            return ""
        kws = keywords or DEFAULT_CHARTER_KEYWORDS
        try:
            resp = httpx.get(
                url,
                follow_redirects=True,
                timeout=10.0,
                headers={"User-Agent": "Mozilla/5.0 (compatible; GaokaoAgentResearch/2.0)"},
            )
            resp.raise_for_status()
            ctype = (resp.headers.get("content-type") or "").lower()
            if "pdf" in ctype or url.lower().endswith(".pdf"):
                doc = fitz.open(stream=resp.content, filetype="pdf")
                text_parts: list[str] = []
                for page in doc[:15]:
                    text_parts.append(page.get_text())
                    try:
                        tables = page.find_tables()
                        for tb in getattr(tables, "tables", [])[:3]:
                            for row in tb.extract()[:25]:
                                row_txt = " | ".join(str(c or "").replace("\n", " ").strip() for c in row)
                                if row_txt.strip(" |"):
                                    text_parts.append(f"| {row_txt} |")
                    except Exception:
                        pass
                doc.close()
                return _extract_relevant_snippets("\n".join(text_parts), kws)

            raw_html = resp.text[:350_000]
            stripped = re.sub(
                r"(?is)<(script|style|noscript|nav|footer|header|aside)[^>]*>.*?</\1>",
                " ",
                raw_html,
            )
            stripped = re.sub(r"(?i)<h[1-6][^>]*>", "\n## ", stripped)
            stripped = re.sub(r"(?i)</(td|th)>", " | ", stripped)
            stripped = re.sub(r"(?i)<(br|p|div|li|tr)[^>]*>", "\n", stripped)
            stripped = re.sub(r"(?s)<[^>]+>", " ", stripped)
            text = html.unescape(stripped)
            return _extract_relevant_snippets(text, kws)
        except Exception:
            return ""


def build_gaokao_perspective_queries(
    *,
    province: str,
    institution_name: str,
    unit_code: str,
    target_year: int,
    major_names: list[str] | None = None,
    gaps: list[EvidenceGap] | None = None,
) -> list[tuple[str, str, str]]:
    """STORM-style 3-perspective routed queries: (dimension, route, query)."""
    maj_hint = " ".join((major_names or [])[:3])
    q1 = f"{institution_name} {target_year} 本科招生章程 {maj_hint} 学费 校区 单科 外语 体检要求"
    q2 = f"{institution_name} {maj_hint} 培养方案 转专业门槛 保研率 就业质量报告"
    if gaps and any(g.category == "regime_break" for g in gaps):
        q3 = f"{province} {institution_name} {unit_code}组 拆组 改码 断档反弹 攻略 劝退"
    else:
        q3 = f"{province} {institution_name} {unit_code}组 {maj_hint} 调剂风险 避坑 涨分 大年 评价"
    return [
        ("charter_hard_rules", "official", q1),
        ("program_quality", "balanced", q2),
        ("market_crowding_signal", "community", q3),
    ]


def build_gaokao_unit_research_questions(
    *,
    province: str,
    institution_name: str,
    unit_code: str,
    target_year: int,
    major_names: list[str] | None = None,
    gaps: list[EvidenceGap] | None = None,
) -> list[str]:
    return [
        q
        for _, _, q in build_gaokao_perspective_queries(
            province=province,
            institution_name=institution_name,
            unit_code=unit_code,
            target_year=target_year,
            major_names=major_names,
            gaps=gaps,
        )
    ]


class HybridEvidenceConnector:
    """Combines fast curated local facts with optional live Tavily search for arbitrary schools."""

    def __init__(
        self,
        *,
        local_connector: LocalCuratedEvidenceConnector | None = None,
        search_client: SearchClient | None = None,
        store: Any | None = None,
        enable_live_search: bool = False,
    ) -> None:
        self.local = local_connector or LocalCuratedEvidenceConnector()
        self.search_client = search_client or TavilyWebSearchClient()
        self.store = store
        self.enable_live_search = enable_live_search

    def lookup_unit_evidence(
        self,
        unit_id: str,
        institution_name: str,
        unit_code: str,
        gaps: list[EvidenceGap],
    ) -> list[EvidenceCard]:
        cards = self.local.lookup_unit_evidence(unit_id, institution_name, unit_code, gaps)
        existing_urls = {c.source_url for c in cards if c.source_url}
        existing_ids = {c.card_id for c in cards}

        # Reuse cached entity-level facts if already stored by DeepResearchEngine!
        if self.store is not None and hasattr(self.store, "get_entity_facts"):
            cached = self.store.get_entity_facts(unit_id, 2026, "charter_hard_rules")
            if cached:
                for raw_card in cached.get("cards", []):
                    c = EvidenceCard.model_validate(raw_card)
                    if c.card_id not in existing_ids and (not c.source_url or c.source_url not in existing_urls):
                        existing_ids.add(c.card_id)
                        if c.source_url:
                            existing_urls.add(c.source_url)
                        cards.append(c)
                return cards

        if not self.enable_live_search or not self.search_client.is_configured():
            return cards

        query = f"{institution_name} {unit_code} 本科招生章程 学费 单科 外语 体检要求"
        try:
            hits = self.search_client.search(
                query,
                max_results=3,
                search_depth="basic",
                include_domains=OFFICIAL_HARD_DOMAINS,
                exclude_domains=MARKETING_EXCLUDE_DOMAINS,
            )
        except TypeError:
            hits = self.search_client.search(query, max_results=3, search_depth="basic")

        _, _, resolved_eff, _ = compile_and_resolve_facts(
            hits,
            entity_key=unit_id,
            target_year=2026,
            unit_id=unit_id,
            institution_name=institution_name,
        )
        for idx, h in enumerate(hits, 1):
            if h.url in existing_urls:
                continue
            existing_urls.add(h.url)
            kind = (
                "counter_evidence"
                if any(k in (h.title + h.snippet) for k in ("风险", "调剂", "色盲", "受限", "退档"))
                else "hard_constraint"
            )
            is_auth = h.source_tier in ("official_edu", "semi_official")
            cards.append(
                EvidenceCard(
                    card_id=f"{unit_id}:live_{idx}",
                    unit_id=unit_id,
                    gap_id=gaps[0].gap_id if gaps else None,
                    kind=kind,  # type: ignore[arg-type]
                    claim=f"{h.title}：{h.snippet[:120]}",
                    source_title=h.title[:140],
                    source_url=h.url,
                    source_excerpt=h.snippet[:320],
                    source_type="official_plan" if h.source_tier == "official_edu" else "web_search",
                    verified_by=f"tavily_live:{h.source_tier}",
                    status="admitted",
                    effect_payload=resolved_eff if (idx == 1 and is_auth) else {},
                )
            )
        return cards

    def lookup_charter_rules(self, institution_name: str, unit_code: str) -> dict[str, Any]:
        base = self.local.lookup_charter_rules(institution_name, unit_code)
        if not self.enable_live_search or not self.search_client.is_configured():
            return base
        hits = self.search_client.search(
            f"{institution_name} 本科招生章程 体检 单科 外语要求", max_results=2, search_depth="basic"
        )
        if hits:
            out = dict(base)
            out["live_charter_links"] = [{"title": h.title, "url": h.url} for h in hits]
            out["live_charter_excerpt"] = hits[0].snippet[:280]
            return out
        return base
