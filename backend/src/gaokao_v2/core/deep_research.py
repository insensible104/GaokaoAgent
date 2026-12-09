"""Domain-agnostic multi-round Deep Research engine (Plan -> Search -> Fetch/Parse -> Reflect -> Follow-up -> Synthesize)."""

from __future__ import annotations

import hashlib
import json
import re
import time
import uuid
from typing import Any, Literal

from .agents import ArtifactGroundingVerifier
from .fact_compiler import DIMENSION_TTL_SECONDS, compile_and_resolve_facts
from .protocols import ModelClient, SearchClient
from .schemas import (
    CompiledFact,
    DeepResearchResult,
    EvidenceCard,
    FactConflict,
    MarketShockEvent,
    ResearchStepLog,
    WebSearchHit,
)
from .tool_scheduler import ToolCallRequest, ToolScheduler, ToolSpec

_COUNTER_TERMS = ("风险", "调剂", "退档", "色盲", "色弱", "受限", "昂贵", "学费", "异地", "偏远", "劝退", "投诉", "差")
_CONSTRAINT_TERMS = ("章程", "选科", "要求", "限制", "单科", "外语", "英语", "体检", "学费", "校区")
_REGIME_TERMS = ("拆组", "改码", "新增", "调整", "合并", "更名", "变动")


def _sha256(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


_TUITION_PATTERNS = (
    re.compile(r"(\d{4,6})\s*元\s*/\s*(?:学)?年"),
    re.compile(r"学费[^\d]{0,8}(\d{4,6})\s*元"),
)
_RESTRICTION_WORDS = ("色盲", "色弱", "单科", "外语语种", "英语语种", "视力", "体检受限")


def _extract_effect_payload(text: str) -> dict[str, Any]:
    """Extract only auditable typed facts from verified excerpts (never magic rank offsets)."""
    eff: dict[str, Any] = {}
    for pat in _TUITION_PATTERNS:
        m = pat.search(text)
        if m:
            val = int(m.group(1))
            if 2000 <= val <= 250000:
                eff["tuition_annual"] = val
                break
    found_rest = [w for w in _RESTRICTION_WORDS if w in text]
    if found_rest:
        eff["charter_restrictions"] = found_rest
    if any(w in text for w in ("拆组", "拆分", "单列", "新设")):
        eff["regime_break"] = True
    if "中外合作" in text:
        eff["is_sino_foreign"] = True
    if "异地校区" in text or "盘锦校区" in text or "沙河校区" in text or "深圳校区" in text:
        eff["is_remote_campus"] = True
    return eff


def _hit_to_card(
    hit: WebSearchHit,
    *,
    unit_id: str,
    idx: int,
) -> EvidenceCard:
    combined = f"{hit.title} {hit.snippet} {hit.fetched_excerpt}".strip()
    if any(t in combined for t in _COUNTER_TERMS):
        kind = "counter_evidence"
    elif any(t in combined for t in _REGIME_TERMS):
        kind = "regime_change"
    elif any(t in combined for t in _CONSTRAINT_TERMS):
        kind = "hard_constraint"
    else:
        kind = "anchor_backfill"

    is_pdf = ".pdf" in hit.url.lower()
    if is_pdf:
        source_type = "official_pdf"
    elif hit.source_tier == "official_edu":
        source_type = "official_plan"
    else:
        source_type = "web_search"

    excerpt = (hit.fetched_excerpt or hit.snippet)[:420].strip()
    claim = (hit.title or excerpt[:60] or "公开检索线索").strip()
    if hit.snippet:
        first_sent = re.split(r"[。！？\n]", hit.snippet.strip())[0][:120]
        if first_sent and first_sent not in claim:
            claim = f"{claim}：{first_sent}"

    eff = _extract_effect_payload(combined) if hit.source_tier in ("official_edu", "semi_official") or is_pdf else {}
    cid_hash = _sha256(f"{unit_id}:{hit.url}:{hit.title}")[:10]
    return EvidenceCard(
        card_id=f"dr_{idx}_{cid_hash}",
        unit_id=unit_id or "GENERAL_RESEARCH",
        kind=kind,  # type: ignore[arg-type]
        claim=claim[:220],
        source_title=hit.title[:160] or "公开网页来源",
        source_url=hit.url,
        source_excerpt=excerpt,
        source_type=source_type,  # type: ignore[arg-type]
        verified_by=f"deep_research:{hit.source_tier}",
        status="admitted",
        effect_payload=eff,
    )


class DeepResearchEngine:
    """Orchestrates concurrent web search, targeted page/PDF extraction, reflection, and synthesis."""

    def __init__(
        self,
        *,
        search_client: SearchClient,
        model_client: ModelClient | None = None,
        store: Any | None = None,
        max_rounds: int = 2,
    ) -> None:
        self.search_client = search_client
        self.model_client = model_client
        self.store = store
        self.max_rounds = max(1, min(3, max_rounds))

    def _cached_search(
        self,
        query: str,
        max_results: int = 4,
        *,
        include_domains: list[str] | None = None,
        exclude_domains: list[str] | None = None,
    ) -> list[WebSearchHit]:
        inc_str = ",".join(include_domains or [])
        exc_str = ",".join(exclude_domains or [])
        qhash = _sha256(f"q:{query}|n:{max_results}|inc:{inc_str}|exc:{exc_str}")
        if self.store is not None:
            cached = self.store.get_vcr(qhash, "web_search_v1")
            if cached is not None:
                _, raw_json = cached
                items = json.loads(raw_json)
                return [WebSearchHit.model_validate(x) for x in items]

        try:
            hits = self.search_client.search(
                query,
                max_results=max_results,
                search_depth="basic",
                include_domains=include_domains,
                exclude_domains=exclude_domains,
            )
        except TypeError:
            hits = self.search_client.search(query, max_results=max_results, search_depth="basic")

        if self.store is not None and hits:
            self.store.put_vcr(
                qhash,
                "web_search_v1",
                self.search_client.provider_name,
                json.dumps([h.model_dump(mode="json") for h in hits], ensure_ascii=False),
            )
        return hits

    def _cached_fetch(self, url: str, keywords: list[str] | None = None) -> str:
        uhash = _sha256(f"u:{url}|kw:{','.join(keywords or [])}")
        if self.store is not None:
            cached = self.store.get_vcr(uhash, "fetch_doc_v1")
            if cached is not None:
                _, raw_json = cached
                return str(json.loads(raw_json).get("text", ""))
        txt = self.search_client.fetch_document(url, keywords=keywords)
        if self.store is not None and txt:
            self.store.put_vcr(
                uhash,
                "fetch_doc_v1",
                self.search_client.provider_name,
                json.dumps({"text": txt}, ensure_ascii=False),
            )
        return txt

    def _plan_sub_questions(
        self,
        topic: str,
        seed_questions: list[str] | None,
    ) -> tuple[list[str], str]:
        if seed_questions:
            return seed_questions[:4], "deterministic"

        if self.model_client is not None:
            resp = self.model_client.complete_json(
                prompt=f"请围绕研究主题拆解 3 到 4 个互补、可直接用于搜索引擎检索的中文子问题（重点覆盖官方规则/条件、量化历年数据、真实反馈与反证风险）：\n主题：{topic}",
                system='Return JSON {"sub_questions": ["..."]}',
                schema_name="deep_research_plan_v1",
                temperature=0.2,
                reasoning_effort="none",
            )
            if resp.mode == "llm" and resp.parsed and isinstance(resp.parsed.get("sub_questions"), list):
                qs = [str(x).strip() for x in resp.parsed["sub_questions"] if str(x).strip()][:4]
                if qs:
                    return qs, "llm"

        clean = topic.strip()
        return [
            f"{clean} 官方招生章程 限制条件 学费 校区",
            f"{clean} 历年录取位次 计划数 变化趋势",
            f"{clean} 培养方案 转专业 就业 深造 去向",
            f"{clean} 调剂风险 避坑 反证 真实评价",
        ], "deterministic"

    def _evaluate_density_and_gaps(
        self,
        topic: str,
        hits: list[WebSearchHit],
        rounds_done: int,
        max_rounds: int,
        reasoning_effort: str = "none",
    ) -> tuple[float, bool, list[str], str]:
        if not hits:
            return 0.0, rounds_done >= max_rounds, ["当前未检索到外部有效页面，请检查联网配置或调整检索关键词。"], "deterministic"

        has_official = any(h.source_tier in ("official_edu", "semi_official") for h in hits)
        has_counter = any(
            any(t in f"{h.title} {h.snippet} {h.fetched_excerpt}" for t in _COUNTER_TERMS)
            for h in hits
        )
        has_constraints = any(
            any(t in f"{h.title} {h.snippet} {h.fetched_excerpt}" for t in _CONSTRAINT_TERMS)
            for h in hits
        )
        has_excerpt = any(len(h.fetched_excerpt) > 120 for h in hits)

        density = 0.25 + min(0.25, len(hits) * 0.03)
        if has_official:
            density += 0.22
        if has_constraints:
            density += 0.12
        if has_counter:
            density += 0.10
        if has_excerpt:
            density += 0.12
        density = round(min(0.98, density), 3)

        gaps: list[str] = []
        if not has_official:
            gaps.append("缺少官方招生网/教育厅/高校官网（.edu.cn/.gov.cn）直接信源")
        if not has_constraints:
            gaps.append("需补充具体单科/体检/外语/学费与校区硬性限制原文")
        if not has_counter:
            gaps.append("缺少不利因素、调剂风险或退档反证信息")

        llm_mode = "deterministic"
        if self.model_client is not None:
            digest = "\n".join(f"- [{h.source_tier}] {h.title}: {h.snippet[:160]}" for h in hits[:8])
            resp = self.model_client.complete_json(
                prompt=f"研究主题：{topic}\n已检索材料：\n{digest}\n评估信息是否足够，缺失什么缺口，给出0-1信息密度。",
                system='Return JSON {"is_sufficient": bool, "information_density": float, "knowledge_gaps": ["..."]}',
                schema_name="deep_research_reflect_v1",
                reasoning_effort=reasoning_effort,
            )
            if resp.mode == "llm" and resp.parsed:
                llm_mode = "llm"
                if isinstance(resp.parsed.get("knowledge_gaps"), list):
                    llm_gaps = [str(g).strip() for g in resp.parsed["knowledge_gaps"] if str(g).strip()]
                    if llm_gaps:
                        gaps = llm_gaps[:4]
                if isinstance(resp.parsed.get("information_density"), (int, float)):
                    density = round(max(0.0, min(1.0, float(resp.parsed["information_density"]))), 3)
                is_suff = bool(resp.parsed.get("is_sufficient", False)) or rounds_done >= max_rounds
                return density, is_suff, gaps, llm_mode

        is_sufficient = (density >= 0.72 and len(gaps) <= 1) or (rounds_done >= max_rounds)
        return density, is_sufficient, gaps, llm_mode

    def _synthesize_report(
        self,
        *,
        topic: str,
        cards: list[EvidenceCard],
        hits: list[WebSearchHit],
        density: float,
        gaps: list[str],
        rounds: int,
        compiled_facts: list[CompiledFact] | None = None,
        fact_conflicts: list[FactConflict] | None = None,
        suggested_shocks: list[MarketShockEvent] | None = None,
        reasoning_effort: str = "none",
    ) -> tuple[str, str]:
        if self.model_client is not None and hits:
            materials = "\n".join(
                f"{i}. [{h.source_tier}] {h.title} ({h.url})\n摘要：{h.snippet[:260]}\n正文摘录：{h.fetched_excerpt[:350]}"
                for i, h in enumerate(hits[:10], 1)
            )
            resp = self.model_client.complete_json(
                prompt=(
                    f"研究主题：{topic}\n信息密度估计：{density:.2f}\n\n已搜集证据材料：\n{materials}\n\n"
                    f"待解决缺口：{gaps}\n请生成结构化中文深度调研报告，重点给出可核查事实、风险反证与明确结论。"
                    "禁止编造具体百分比录取概率。"
                ),
                system='Return JSON {"report_markdown": "..."}',
                schema_name="deep_research_synthesize_v1",
                temperature=0.2,
                reasoning_effort=reasoning_effort,
            )
            if resp.mode == "llm" and resp.parsed and resp.parsed.get("report_markdown"):
                cand = str(resp.parsed["report_markdown"])
                if not ArtifactGroundingVerifier.FAKE_INTRA_PROB_RE.search(cand):
                    return cand, "llm"

        lines = [
            f"# 深度调研报告：{topic}",
            "",
            f"- **检索轮次**: `{rounds}` 轮（并行检索 + 目标原文抽取 + 事实编译） | **信源数**: `{len(hits)}` 条 | **信息密度**: `{density:.0%}`",
            "",
        ]
        if compiled_facts:
            lines.extend(["## 已编译可执行结构化事实", ""])
            for cf in compiled_facts:
                cached_tag = " `[实体库命中]`" if cf.cached else ""
                yr_tag = f" ({cf.fact_year}年)" if cf.fact_year else ""
                lines.append(
                    f"- **{cf.field_name}** = `{cf.value}`{yr_tag} · `{cf.source_tier}`{cached_tag} · 摘录：{cf.quote[:90]}"
                )
            lines.append("")

        if fact_conflicts:
            lines.extend(["## 权威与时效冲突仲裁", ""])
            for conf in fact_conflicts[:5]:
                lines.append(
                    f"- **{conf.field_name}**：采信 `{conf.winning_value}`（{conf.winning_source_tier}/{conf.winning_year or '-'}）"
                    f"，否决 `{conf.overridden_value}`（{conf.overridden_source_tier}/{conf.overridden_year or '-'}）—— {conf.reason}"
                )
            lines.append("")

        lines.extend(["## 核心发现与官方事实摘录", ""])
        positives = [c for c in cards if c.kind != "counter_evidence"]
        counters = [c for c in cards if c.kind == "counter_evidence"]

        if positives:
            for c in positives[:6]:
                link_part = f"（[来源]({c.source_url})）" if c.source_url else ""
                lines.append(f"- **[{c.kind}] {c.claim}**{link_part}")
                if c.source_excerpt:
                    lines.append(f"  > {c.source_excerpt[:260]}")
        else:
            lines.append("- 当前公开检索暂未直接抓取到结构化官方条款原文，请参考下方待核查项与原始网页链接。")

        lines.extend(["", "## 反证与避坑提示", ""])
        if counters:
            for c in counters[:5]:
                link_part = f"（[来源]({c.source_url})）" if c.source_url else ""
                lines.append(f"- **⚠️ {c.claim}**{link_part}")
                if c.source_excerpt:
                    lines.append(f"  > {c.source_excerpt[:240]}")
        else:
            lines.append("- 暂未检出显著负面调剂或限制条款；建议重点核对最新年度培养方案、转专业比例及学费住宿细节。")

        if suggested_shocks:
            lines.extend(["", "## 建议导入博弈沙盘的市场冲击信号", ""])
            for sk in suggested_shocks:
                lines.append(f"- **{sk.title}**（类型 `{sk.shock_type}`，建议强度 `{sk.intensity:.0%}`）：{sk.description}")

        if gaps:
            lines.extend(["", "## 仍需进一步核对的要点", ""])
            for g in gaps:
                lines.append(f"- {g}")

        if hits:
            lines.extend(["", "## 检索信源清单", ""])
            for i, h in enumerate(hits[:10], 1):
                lines.append(f"{i}. `{h.source_tier}` [{h.title}]({h.url})")

        return "\n".join(lines).strip(), "deterministic"

    def research(
        self,
        topic: str,
        *,
        unit_id: str | None = None,
        seed_questions: list[str] | None = None,
        fetch_keywords: list[str] | None = None,
        max_rounds: int | None = None,
        entity_key: str | None = None,
        target_year: int = 2026,
        force_refresh: bool = False,
        official_domains: list[str] | None = None,
        exclude_domains: list[str] | None = None,
        perspective_queries: list[tuple[str, str, str]] | None = None,
        institution_name: str | None = None,
        reasoning_mode: Literal["fast", "deep"] = "fast",
    ) -> DeepResearchResult:
        deep_effort = "low" if reasoning_mode == "deep" else "none"
        rounds_cap = max(1, min(3, max_rounds or self.max_rounds))
        eff_entity_key = entity_key or unit_id
        use_entity_cache = bool(self.store is not None and (entity_key is not None or perspective_queries is not None) and hasattr(self.store, "get_entity_facts"))

        steps: list[ResearchStepLog] = []
        all_hits: list[WebSearchHit] = []
        seen_urls: set[str] = set()
        llm_mode = "deterministic"

        # Determine routed queries across 3 perspectives (with entity-scoped cache check)
        t0 = time.perf_counter()
        cache_hits = 0
        cache_misses = 0
        cached_compiled: list[CompiledFact] = []
        cached_conflicts: list[FactConflict] = []
        cached_cards: list[EvidenceCard] = []

        if perspective_queries:
            plan_specs = list(perspective_queries)
        else:
            planned_qs, plan_mode = self._plan_sub_questions(topic, seed_questions)
            if plan_mode == "llm":
                llm_mode = "llm"
            plan_specs = []
            for idx_q, q in enumerate(planned_qs):
                if idx_q == 0:
                    plan_specs.append(("charter_hard_rules", "official", q))
                elif idx_q == len(planned_qs) - 1:
                    plan_specs.append(("market_crowding_signal", "community", q))
                else:
                    plan_specs.append(("program_quality", "balanced", q))

        routed_missing: list[tuple[str, str, str]] = []
        if use_entity_cache and not force_refresh and eff_entity_key:
            seen_dims: set[str] = set()
            for dim, route, q in plan_specs:
                if dim not in seen_dims:
                    seen_dims.add(dim)
                    cached_rec = self.store.get_entity_facts(eff_entity_key, target_year, dim)
                    if cached_rec is not None:
                        cache_hits += 1
                        for f in cached_rec.get("facts", []):
                            cached_compiled.append(CompiledFact.model_validate({**f, "cached": True}))
                        for cf in cached_rec.get("conflicts", []):
                            cached_conflicts.append(FactConflict.model_validate(cf))
                        for rc in cached_rec.get("cards", []):
                            cached_cards.append(EvidenceCard.model_validate(rc))
                        for sr in cached_rec.get("sources", []):
                            h = WebSearchHit.model_validate(sr)
                            if h.url and h.url not in seen_urls:
                                seen_urls.add(h.url)
                                all_hits.append(h)
                        steps.append(
                            ResearchStepLog(
                                round_index=1,
                                phase="plan",
                                message=f"实体事实库命中 [{dim}]（跳过重复联网搜索）",
                                queries=[q],
                                duration_ms=0.5,
                            )
                        )
                        continue
                cache_misses += 1
                routed_missing.append((dim, route, q))
        else:
            routed_missing = list(plan_specs)

        sub_questions = [q for _, _, q in plan_specs]
        if not use_entity_cache or force_refresh or cache_hits == 0:
            steps.append(
                ResearchStepLog(
                    round_index=1,
                    phase="plan",
                    message=f"拆解 {len(sub_questions)} 个分级视角检索方向（官方规则 / 培养质量 / 市场信号）",
                    queries=sub_questions,
                    duration_ms=round((time.perf_counter() - t0) * 1000.0, 1),
                )
            )

        density = 0.0
        is_sufficient = False
        gaps: list[str] = []
        rounds_executed = 0

        if routed_missing:
            queries_for_round: list[tuple[str, str, str]] = list(routed_missing)
            for r_idx in range(1, rounds_cap + 1):
                rounds_executed = r_idx
                t_search = time.perf_counter()

                def _search_handler(a: dict[str, Any]) -> list[dict[str, Any]]:
                    route = str(a.get("route") or "balanced")
                    q_txt = str(a["query"])
                    if route == "official" and official_domains:
                        res_hits = self._cached_search(
                            q_txt,
                            max_results=4,
                            include_domains=official_domains,
                            exclude_domains=exclude_domains,
                        )
                        if res_hits:
                            return [h.model_dump(mode="json") for h in res_hits]
                    if route in ("official", "balanced") and exclude_domains:
                        res_hits = self._cached_search(q_txt, max_results=4, exclude_domains=exclude_domains)
                    else:
                        res_hits = self._cached_search(q_txt, max_results=4)
                    return [h.model_dump(mode="json") for h in res_hits]

                sched = ToolScheduler(
                    specs=[
                        ToolSpec(
                            name="web_search",
                            description="Tier-routed concurrent web search with SQLite cache",
                            read_only=True,
                            handler=_search_handler,
                        ),
                        ToolSpec(
                            name="fetch_doc",
                            description="Fetch and extract targeted excerpt from webpage or PDF",
                            read_only=True,
                            handler=lambda a: self._cached_fetch(a["url"], keywords=fetch_keywords),
                        ),
                    ],
                    max_calls=16,
                    max_workers=4,
                )
                search_reqs = [
                    ToolCallRequest(
                        call_id=f"s_{r_idx}_{i}",
                        tool_name="web_search",
                        args={"query": q, "route": route, "dimension": dim},
                    )
                    for i, (dim, route, q) in enumerate(queries_for_round)
                ]
                search_results, _ = sched.execute_batch(search_reqs)
                new_hits: list[WebSearchHit] = []
                for res in search_results:
                    if res.ok and isinstance(res.output, list):
                        for item in res.output:
                            h = WebSearchHit.model_validate(item)
                            if h.url and h.url not in seen_urls:
                                seen_urls.add(h.url)
                                new_hits.append(h)
                                all_hits.append(h)

                steps.append(
                    ResearchStepLog(
                        round_index=r_idx,
                        phase="search",
                        message=f"第 {r_idx} 轮分级并发检索完成，新增 {len(new_hits)} 条去重信源",
                        queries=[q for _, _, q in queries_for_round],
                        hits=len(new_hits),
                        duration_ms=round((time.perf_counter() - t_search) * 1000.0, 1),
                    )
                )

                # Targeted document fetch on top 2 authority URLs not yet extracted
                fetch_candidates = sorted(
                    [h for h in new_hits if h.url and not h.fetched_excerpt],
                    key=lambda h: (
                        0 if h.source_tier == "official_edu" else 1 if h.source_tier == "semi_official" else 2,
                        -h.score,
                    ),
                )[:2]
                if fetch_candidates:
                    t_fetch = time.perf_counter()
                    fetch_reqs = [
                        ToolCallRequest(call_id=f"f_{r_idx}_{i}", tool_name="fetch_doc", args={"url": h.url})
                        for i, h in enumerate(fetch_candidates)
                    ]
                    fetch_results, _ = sched.execute_batch(fetch_reqs)
                    extracted_cnt = 0
                    for h, f_res in zip(fetch_candidates, fetch_results):
                        if f_res.ok and isinstance(f_res.output, str) and f_res.output.strip():
                            h.fetched_excerpt = f_res.output.strip()
                            extracted_cnt += 1
                    steps.append(
                        ResearchStepLog(
                            round_index=r_idx,
                            phase="fetch_parse",
                            message=f"深度抓取解析 {len(fetch_candidates)} 篇原文/章程，成功提取 {extracted_cnt} 篇核心摘录",
                            queries=[h.url for h in fetch_candidates],
                            hits=extracted_cnt,
                            duration_ms=round((time.perf_counter() - t_fetch) * 1000.0, 1),
                        )
                    )

                t_ref = time.perf_counter()
                density, is_sufficient, gaps, ref_mode = self._evaluate_density_and_gaps(
                    topic, all_hits, r_idx, rounds_cap, reasoning_effort=deep_effort
                )
                if ref_mode == "llm":
                    llm_mode = "llm"
                steps.append(
                    ResearchStepLog(
                        round_index=r_idx,
                        phase="reflect",
                        message=f"第 {r_idx} 轮反思：信息密度 {density:.2f}，缺口 {len(gaps)} 项，继续追搜={not is_sufficient}",
                        hits=len(all_hits),
                        duration_ms=round((time.perf_counter() - t_ref) * 1000.0, 1),
                    )
                )
                if is_sufficient or not gaps or r_idx >= rounds_cap:
                    break

                followups: list[tuple[str, str, str]] = []
                for gap in gaps[:2]:
                    if "官方" in gap:
                        followups.append(("charter_hard_rules", "official", f"{topic} 招生网 招生章程"))
                    elif "反证" in gap or "不利" in gap:
                        followups.append(("market_crowding_signal", "community", f"{topic} 调剂风险 避坑 体检 色盲 限制"))
                    else:
                        followups.append(("program_quality", "balanced", f"{topic} 学费 校区 转专业 保研 就业"))
                queries_for_round = followups
        else:
            rounds_executed = 1
            density, is_sufficient, gaps, _ = self._evaluate_density_and_gaps(
                topic, all_hits, 1, 1, reasoning_effort=deep_effort
            )

        # Compile structured facts & resolve authority/temporal conflicts across ALL hits
        eff_key_str = eff_entity_key or f"TOPIC:{_sha256(topic)[:10]}"
        compiled_facts, fact_conflicts, resolved_eff, suggested_shocks = compile_and_resolve_facts(
            all_hits,
            entity_key=eff_key_str,
            target_year=target_year,
            unit_id=unit_id,
            institution_name=institution_name,
            model_client=self.model_client,
            reasoning_effort="none",
        )

        # Preserve cached marker for dimensions that came from entity store
        cached_field_set = {(cf.dimension, cf.field_name) for cf in cached_compiled}
        if cache_hits > 0 and not routed_missing:
            compiled_facts = [
                cf.model_copy(update={"cached": True}) if (cf.dimension, cf.field_name) in cached_field_set else cf
                for cf in compiled_facts
            ]

        sorted_hits = sorted(
            all_hits,
            key=lambda h: (
                0 if h.source_tier == "official_edu" else 1 if h.source_tier == "semi_official" else 2 if h.source_tier == "web_search" else 3,
                -len(h.fetched_excerpt),
                -h.score,
            ),
        )
        cards = [
            _hit_to_card(h, unit_id=unit_id or "GENERAL_RESEARCH", idx=i)
            for i, h in enumerate(sorted_hits[:8], 1)
        ]
        # Attach compiled hard effect payload onto top authoritative card only
        if resolved_eff:
            for c in cards:
                if c.source_type in ("official_pdf", "official_plan") or (
                    c.verified_by and any(t in c.verified_by for t in ("official_edu", "semi_official"))
                ):
                    merged_eff = dict(c.effect_payload or {})
                    merged_eff.update(resolved_eff)
                    c.effect_payload = merged_eff
                    break

        # Persist freshly retrieved dimensions into Entity Fact Store
        if use_entity_cache and eff_entity_key and routed_missing:
            missed_dims = {d for d, _, _ in routed_missing}
            for dim in missed_dims:
                dim_facts = [f.model_dump(mode="json") for f in compiled_facts if f.dimension == dim]
                dim_conflicts = [cf.model_dump(mode="json") for cf in fact_conflicts] if dim == "charter_hard_rules" else []
                dim_cards = [
                    c.model_dump(mode="json")
                    for c in cards[:4]
                    if (dim == "charter_hard_rules" and c.source_type in ("official_pdf", "official_plan"))
                    or dim != "charter_hard_rules"
                ]
                dim_sources = [h.model_dump(mode="json") for h in sorted_hits[:6]]
                self.store.put_entity_facts(
                    eff_entity_key,
                    target_year,
                    dim,
                    facts=dim_facts,
                    conflicts=dim_conflicts,
                    cards=dim_cards,
                    sources=dim_sources,
                    ttl_seconds=DIMENSION_TTL_SECONDS.get(dim, 30 * 86400),
                )

        t_syn = time.perf_counter()
        report_md, syn_mode = self._synthesize_report(
            topic=topic,
            cards=cards,
            hits=sorted_hits,
            density=density,
            gaps=gaps,
            rounds=rounds_executed,
            compiled_facts=compiled_facts,
            fact_conflicts=fact_conflicts,
            suggested_shocks=suggested_shocks,
            reasoning_effort=deep_effort,
        )
        if syn_mode == "llm":
            llm_mode = "llm"
        steps.append(
            ResearchStepLog(
                round_index=rounds_executed,
                phase="synthesize",
                message=f"报告合成完毕（{len(compiled_facts)} 条结构化事实 / {len(fact_conflicts)} 项冲突仲裁 / {len(cards)} 张证据卡，模式：{syn_mode}）",
                hits=len(cards),
                duration_ms=round((time.perf_counter() - t_syn) * 1000.0, 1),
            )
        )

        return DeepResearchResult(
            research_id=f"dr_{uuid.uuid4().hex[:10]}",
            topic=topic,
            unit_id=unit_id,
            entity_key=eff_entity_key,
            rounds_executed=rounds_executed,
            search_provider=self.search_client.provider_name if self.search_client.is_configured() else f"{self.search_client.provider_name}_unconfigured",
            llm_mode=llm_mode,  # type: ignore[arg-type]
            information_density=density,
            is_sufficient=is_sufficient,
            cache_hits=cache_hits,
            cache_misses=cache_misses,
            sub_questions=sub_questions,
            knowledge_gaps=gaps,
            compiled_facts=compiled_facts,
            fact_conflicts=fact_conflicts,
            suggested_market_shocks=suggested_shocks,
            evidence_cards=cards,
            steps=steps,
            report_markdown=report_md,
            sources=[h.model_dump(mode="json") for h in sorted_hits[:12]],
        )
