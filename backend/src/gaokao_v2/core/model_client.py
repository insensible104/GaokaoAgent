"""OpenAI-compatible model client with multi-provider resolution, strict timeout, fallback, and VCR."""

from __future__ import annotations

import hashlib
import json
import os
import re
import time
from pathlib import Path
from typing import Any

import httpx
from dotenv import load_dotenv

from .schemas import ModelResponse

_THINK_TAG_RE = re.compile(r"(?is)<think>.*?</think>")
_CODE_FENCE_RE = re.compile(r"(?is)^```(?:json)?\s*(.*?)\s*```$")


def _parse_json_object(text: str) -> dict[str, Any] | None:
    """Parse dict JSON cleanly even if reasoning tags or markdown fences wrap the object."""
    cleaned = _THINK_TAG_RE.sub("", text or "").strip()
    m_fence = _CODE_FENCE_RE.match(cleaned)
    if m_fence:
        cleaned = m_fence.group(1).strip()
    for cand in (cleaned,):
        try:
            loaded = json.loads(cand)
            if isinstance(loaded, dict):
                return loaded
        except json.JSONDecodeError:
            pass
    start = cleaned.find("{")
    end = cleaned.rfind("}")
    if 0 <= start < end:
        try:
            loaded = json.loads(cleaned[start : end + 1])
            if isinstance(loaded, dict):
                return loaded
        except json.JSONDecodeError:
            pass
    return None


def _prompt_hash(prompt: str, system: str) -> str:
    return hashlib.sha256(f"{system}\n---\n{prompt}".encode("utf-8")).hexdigest()


def _detect_image_mime(b64_data: str, default_mime: str = "image/jpeg") -> str:
    s = (b64_data or "").strip()
    if s.startswith("data:"):
        head = s.split(";", 1)[0]
        if ":" in head:
            return head.split(":", 1)[1] or default_mime
    if s.startswith("iVBOR"):
        return "image/png"
    if s.startswith("/9j/"):
        return "image/jpeg"
    if s.startswith("UklGR"):
        return "image/webp"
    if s.startswith("R0lGOD"):
        return "image/gif"
    return default_mime


def _strip_data_uri_prefix(b64_data: str) -> str:
    s = (b64_data or "").strip()
    if s.startswith("data:") and "," in s:
        return s.split(",", 1)[1].strip()
    return s


def _vision_prompt_hash(prompt: str, system: str, images: list[str]) -> str:
    img_digests = [hashlib.sha256(_strip_data_uri_prefix(img).encode("utf-8")).hexdigest() for img in images]
    joined = "|".join(img_digests)
    return hashlib.sha256(f"{system}\n---\n{prompt}\n---\n{joined}".encode("utf-8")).hexdigest()


def load_env_files() -> list[str]:
    """Load backend/.env and root .env without overriding already-set process env vars."""
    loaded: list[str] = []
    root = Path(__file__).resolve().parents[4]
    for candidate in (root / "backend" / ".env", root / ".env"):
        if candidate.is_file():
            load_dotenv(candidate, override=False)
            loaded.append(str(candidate))
    return loaded


class OpenAICompatibleModelClient:
    """Calls DeepSeek / Qwen / OpenAI / Ollama via env config, or marks honest fallback without crashing."""

    PROVIDER_DEFAULTS = {
        "deepseek": ("DEEPSEEK_API_KEY", "https://api.deepseek.com/v1", "deepseek-chat"),
        "qwen": ("QWEN_API_KEY", "https://dashscope.aliyuncs.com/compatible-mode/v1", "qwen-plus"),
        "openai": ("OPENAI_API_KEY", "https://api.openai.com/v1", "gpt-4o-mini"),
    }

    def __init__(
        self,
        *,
        store: Any | None = None,
        vcr_mode: str | None = None,
        timeout_seconds: float = 15.0,
        provider_override: str | None = None,
        cooldown_seconds: float = 60.0,
    ) -> None:
        self.store = store
        self.vcr_mode = (vcr_mode or os.getenv("GAOKAO_VCR_MODE", "off")).strip().lower()
        self.timeout_seconds = timeout_seconds
        self.provider_override = provider_override
        self.cooldown_seconds = cooldown_seconds
        self._cooldown_until: dict[str, float] = {}

    def _cloud_provider_cfg(self, prov: str) -> tuple[str, str, str, str] | None:
        if prov not in self.PROVIDER_DEFAULTS:
            return None
        key_env, default_base, default_model = self.PROVIDER_DEFAULTS[prov]
        api_key = os.getenv(key_env, "").strip()
        if not api_key:
            return None
        if prov == "qwen":
            base_url = (
                os.getenv("QWEN_BASE_URL", "").strip()
                or os.getenv("OPENAI_API_BASE", "").strip()
                or default_base
            )
            model_name = os.getenv("QWEN_MODEL", "").strip() or default_model
        else:
            base_url = os.getenv(f"{prov.upper()}_BASE_URL", "").strip() or default_base
            model_name = os.getenv(f"{prov.upper()}_MODEL", "").strip() or default_model
        return (prov, api_key, base_url, model_name)

    def _ollama_root_url(self) -> str | None:
        base = os.getenv("OLLAMA_BASE_URL", "").strip().rstrip("/")
        if not base:
            return None
        if base.endswith("/v1"):
            return base[:-3].rstrip("/")
        return base

    def _ollama_cfg(self) -> tuple[str, str, str, str] | None:
        base = os.getenv("OLLAMA_BASE_URL", "").strip()
        model = os.getenv("OLLAMA_MODEL", "").strip()
        if not base or not model:
            return None
        v1_base = base.rstrip("/")
        if not v1_base.endswith("/v1"):
            v1_base = f"{v1_base}/v1"
        return ("local", "ollama", v1_base, model)

    def _vision_candidates(self) -> list[tuple[str, str, str, str]]:
        primary = self.configured_provider()
        if primary is None:
            return []
        candidates: list[tuple[str, str, str, str]] = []
        if primary[0] == "local":
            vis_model = (
                os.getenv("VISION_MODEL", "").strip()
                or os.getenv("OLLAMA_VISION_MODEL", "").strip()
                or primary[3]
            )
            if vis_model:
                candidates.append(("local", primary[1], primary[2], vis_model))
        else:
            candidates.append(self._map_cloud_vision_cfg(primary))
        if primary[0] == "local":
            for prov in ("qwen", "openai"):
                cfg = self._cloud_provider_cfg(prov)
                if cfg is not None:
                    candidates.append(self._map_cloud_vision_cfg(cfg))
        return [c for c in candidates if c[0] != "deepseek"]

    def _map_cloud_vision_cfg(self, cfg: tuple[str, str, str, str]) -> tuple[str, str, str, str]:
        prov, api_key, base_url, model_name = cfg
        if prov == "qwen":
            vmodel = os.getenv("QWEN_VISION_MODEL", "").strip() or (
                model_name if "vl" in model_name.lower() else "qwen-vl-plus"
            )
            return (prov, api_key, base_url, vmodel)
        if prov == "openai":
            vmodel = os.getenv("OPENAI_VISION_MODEL", "").strip() or model_name
            return (prov, api_key, base_url, vmodel)
        return cfg

    def configured_vision_model(self) -> str | None:
        cands = self._vision_candidates()
        if not cands:
            return None
        prov, _, _, model = cands[0]
        return f"{prov}:{model}"

    def check_ollama_warm(self, timeout_seconds: float = 0.8) -> bool:
        primary = self.configured_provider()
        if primary is None or primary[0] != "local":
            return False
        root = self._ollama_root_url()
        if not root:
            return False
        targets = {
            primary[3].lower(),
            primary[3].split(":")[0].lower(),
        }
        vis = os.getenv("VISION_MODEL", "").strip().lower()
        if vis:
            targets.add(vis)
            targets.add(vis.split(":")[0])
        try:
            with httpx.Client(timeout=httpx.Timeout(timeout=timeout_seconds, connect=0.5)) as client:
                resp = client.get(f"{root}/api/ps")
            if resp.status_code != 200:
                return False
            data = resp.json()
            for item in data.get("models", []) or []:
                name = str(item.get("name") or item.get("model") or "").strip().lower()
                if name in targets or name.split(":")[0] in targets:
                    return True
            return False
        except Exception:
            return False

    def warmup_ollama(self, keep_alive: str = "15m", timeout_seconds: float = 120.0) -> dict[str, Any]:
        t0 = time.perf_counter()
        primary = self.configured_provider()
        if primary is None or primary[0] != "local":
            return {
                "warmed": False,
                "ollama_warm": False,
                "model": None,
                "vision_model": self.configured_vision_model(),
                "latency_ms": 0.0,
                "detail": "not_local_provider",
            }
        root = self._ollama_root_url()
        if not root:
            return {
                "warmed": False,
                "ollama_warm": False,
                "model": primary[3],
                "vision_model": self.configured_vision_model(),
                "latency_ms": 0.0,
                "detail": "ollama_base_url_missing",
            }
        try:
            with httpx.Client(timeout=httpx.Timeout(timeout=timeout_seconds, connect=1.5)) as client:
                resp = client.post(
                    f"{root}/api/generate",
                    json={"model": primary[3], "prompt": "", "keep_alive": keep_alive},
                )
            resp.raise_for_status()
            warm_now = self.check_ollama_warm(timeout_seconds=1.0)
            return {
                "warmed": True,
                "ollama_warm": warm_now,
                "model": primary[3],
                "vision_model": self.configured_vision_model(),
                "latency_ms": round((time.perf_counter() - t0) * 1000.0, 2),
                "detail": "loaded",
            }
        except Exception as exc:
            return {
                "warmed": False,
                "ollama_warm": self.check_ollama_warm(timeout_seconds=0.8),
                "model": primary[3],
                "vision_model": self.configured_vision_model(),
                "latency_ms": round((time.perf_counter() - t0) * 1000.0, 2),
                "detail": f"{type(exc).__name__}: {exc}"[:160],
            }

    def configured_provider(self) -> tuple[str, str, str, str] | None:
        provider = (
            self.provider_override
            if self.provider_override is not None
            else os.getenv("LLM_PROVIDER", "none")
        ).strip().lower()
        if provider in ("none", "deterministic", "off"):
            return None
        if provider in ("local", "ollama"):
            return self._ollama_cfg()
        if provider == "":
            for prov in ("deepseek", "qwen", "openai"):
                cfg = self._cloud_provider_cfg(prov)
                if cfg is not None:
                    return cfg
            return None
        return self._cloud_provider_cfg(provider)

    def _candidate_providers(self) -> list[tuple[str, str, str, str]]:
        """Primary provider first; if local Ollama is configured, also allow cloud fallback if configured."""
        primary = self.configured_provider()
        if primary is None:
            return []
        candidates = [primary]
        if primary[0] == "local":
            for prov in ("deepseek", "qwen", "openai"):
                cfg = self._cloud_provider_cfg(prov)
                if cfg is not None:
                    candidates.append(cfg)
        return candidates

    def complete_json(
        self,
        *,
        prompt: str,
        system: str,
        schema_name: str,
        temperature: float = 0.0,
        reasoning_effort: str | None = None,
    ) -> ModelResponse:
        t0 = time.perf_counter()
        ph = _prompt_hash(prompt, system)

        if self.vcr_mode == "replay" and self.store is not None:
            cached = self.store.get_vcr(ph, schema_name)
            if cached is not None:
                model_name, raw_json = cached
                data = json.loads(raw_json)
                return ModelResponse(
                    content=data.get("content", ""),
                    parsed=data.get("parsed"),
                    mode="llm",
                    model_name=f"{model_name} (vcr-replay)",
                    tokens_used=int(data.get("tokens_used", 0)),
                    latency_ms=round((time.perf_counter() - t0) * 1000.0, 2),
                )
            return ModelResponse(
                mode="fallback",
                fallback_reason="vcr_tape_miss",
                latency_ms=round((time.perf_counter() - t0) * 1000.0, 2),
            )

        candidates = self._candidate_providers()
        if not candidates:
            return ModelResponse(
                mode="fallback",
                fallback_reason="api_key_not_configured_or_disabled",
                latency_ms=round((time.perf_counter() - t0) * 1000.0, 2),
            )

        errors: list[str] = []
        now_mono = time.monotonic()
        for provider, api_key, base_url, model_name in candidates:
            if now_mono < self._cooldown_until.get(provider, 0.0):
                errors.append(f"{provider}:cooldown")
                continue
            req_timeout = (
                httpx.Timeout(timeout=max(120.0, self.timeout_seconds), connect=1.5)
                if provider == "local"
                else httpx.Timeout(timeout=self.timeout_seconds, connect=5.0)
            )
            payload: dict[str, Any] = {
                "model": model_name,
                "temperature": temperature,
                "response_format": {"type": "json_object"},
                "messages": [
                    {"role": "system", "content": system},
                    {"role": "user", "content": prompt},
                ],
            }
            if provider == "local":
                raw_eff = (
                    reasoning_effort
                    if reasoning_effort is not None
                    else os.getenv("OLLAMA_REASONING_EFFORT", "none")
                )
                resolved_eff = raw_eff.strip().lower()
                if resolved_eff:
                    payload["reasoning_effort"] = resolved_eff
            try:
                with httpx.Client(timeout=req_timeout) as client:
                    resp = client.post(
                        f"{base_url.rstrip('/')}/chat/completions",
                        headers={
                            "Authorization": f"Bearer {api_key}",
                            "Content-Type": "application/json",
                        },
                        json=payload,
                    )
                resp.raise_for_status()
                body = resp.json()
                text = body["choices"][0]["message"]["content"]
                tokens = int(body.get("usage", {}).get("total_tokens", 0))
                parsed = _parse_json_object(text)

                if self.vcr_mode == "record" and self.store is not None:
                    self.store.put_vcr(
                        ph,
                        schema_name,
                        f"{provider}:{model_name}",
                        json.dumps({"content": text, "parsed": parsed, "tokens_used": tokens}, ensure_ascii=False),
                    )

                return ModelResponse(
                    content=text,
                    parsed=parsed,
                    mode="llm",
                    model_name=f"{provider}:{model_name}",
                    tokens_used=tokens,
                    latency_ms=round((time.perf_counter() - t0) * 1000.0, 2),
                )
            except Exception as exc:
                errors.append(f"{provider}:{type(exc).__name__}")
                if isinstance(exc, (httpx.ConnectError, httpx.ConnectTimeout)) or (
                    isinstance(exc, httpx.HTTPStatusError) and exc.response.status_code in (400, 401, 402, 403)
                ):
                    self._cooldown_until[provider] = time.monotonic() + self.cooldown_seconds

        return ModelResponse(
            mode="fallback",
            fallback_reason="; ".join(errors)[:160],
            latency_ms=round((time.perf_counter() - t0) * 1000.0, 2),
        )

    def complete_vision_json(
        self,
        *,
        prompt: str,
        system: str,
        image_base64_list: list[str],
        schema_name: str,
        temperature: float = 0.0,
        reasoning_effort: str | None = None,
        mime_type: str = "image/jpeg",
    ) -> ModelResponse:
        t0 = time.perf_counter()
        if not image_base64_list:
            return ModelResponse(
                mode="fallback",
                fallback_reason="empty_image_list",
                latency_ms=round((time.perf_counter() - t0) * 1000.0, 2),
            )
        ph = _vision_prompt_hash(prompt, system, image_base64_list)
        if self.vcr_mode == "replay" and self.store is not None:
            cached = self.store.get_vcr(ph, schema_name)
            if cached is not None:
                model_name, raw_json = cached
                data = json.loads(raw_json)
                return ModelResponse(
                    content=data.get("content", ""),
                    parsed=data.get("parsed"),
                    mode="llm",
                    model_name=f"{model_name} (vcr-replay)",
                    tokens_used=int(data.get("tokens_used", 0)),
                    latency_ms=round((time.perf_counter() - t0) * 1000.0, 2),
                )
            return ModelResponse(
                mode="fallback",
                fallback_reason="vcr_tape_miss",
                latency_ms=round((time.perf_counter() - t0) * 1000.0, 2),
            )

        candidates = self._vision_candidates()
        if not candidates:
            return ModelResponse(
                mode="fallback",
                fallback_reason="vision_provider_not_configured",
                latency_ms=round((time.perf_counter() - t0) * 1000.0, 2),
            )

        user_content: list[dict[str, Any]] = [{"type": "text", "text": prompt}]
        raw_images: list[str] = []
        for raw_img in image_base64_list:
            b64_clean = _strip_data_uri_prefix(raw_img)
            raw_images.append(b64_clean)
            if raw_img.strip().startswith("data:"):
                uri = raw_img.strip()
            else:
                detected = _detect_image_mime(b64_clean, default_mime=mime_type)
                uri = f"data:{detected};base64,{b64_clean}"
            user_content.append({"type": "image_url", "image_url": {"url": uri}})

        errors: list[str] = []
        now_mono = time.monotonic()
        for provider, api_key, base_url, model_name in candidates:
            if now_mono < self._cooldown_until.get(provider, 0.0):
                errors.append(f"{provider}:cooldown")
                continue
            req_timeout = (
                httpx.Timeout(timeout=max(120.0, self.timeout_seconds), connect=1.5)
                if provider == "local"
                else httpx.Timeout(timeout=max(30.0, self.timeout_seconds), connect=5.0)
            )
            payload: dict[str, Any] = {
                "model": model_name,
                "temperature": temperature,
                "response_format": {"type": "json_object"},
                "messages": [
                    {"role": "system", "content": system},
                    {"role": "user", "content": user_content},
                ],
            }
            resolved_eff = ""
            if provider == "local":
                raw_eff = (
                    reasoning_effort
                    if reasoning_effort is not None
                    else os.getenv("OLLAMA_REASONING_EFFORT", "none")
                )
                resolved_eff = raw_eff.strip().lower()
                if resolved_eff:
                    payload["reasoning_effort"] = resolved_eff
            try:
                text = ""
                tokens = 0
                with httpx.Client(timeout=req_timeout) as client:
                    resp = client.post(
                        f"{base_url.rstrip('/')}/chat/completions",
                        headers={
                            "Authorization": f"Bearer {api_key}",
                            "Content-Type": "application/json",
                        },
                        json=payload,
                    )
                    if resp.status_code == 400 and provider == "local":
                        root = self._ollama_root_url()
                        if root:
                            native_payload: dict[str, Any] = {
                                "model": model_name,
                                "stream": False,
                                "format": "json",
                                "messages": [
                                    {"role": "system", "content": system},
                                    {"role": "user", "content": prompt, "images": raw_images},
                                ],
                                "options": {"temperature": temperature},
                            }
                            if resolved_eff == "none":
                                native_payload["think"] = False
                            resp = client.post(f"{root}/api/chat", json=native_payload)
                            resp.raise_for_status()
                            body = resp.json()
                            text = str(body.get("message", {}).get("content", ""))
                            tokens = int(body.get("prompt_eval_count", 0)) + int(body.get("eval_count", 0))
                        else:
                            resp.raise_for_status()
                    else:
                        resp.raise_for_status()
                        body = resp.json()
                        text = body["choices"][0]["message"]["content"]
                        tokens = int(body.get("usage", {}).get("total_tokens", 0))

                parsed = _parse_json_object(text)
                if self.vcr_mode == "record" and self.store is not None:
                    self.store.put_vcr(
                        ph,
                        schema_name,
                        f"{provider}:{model_name}",
                        json.dumps({"content": text, "parsed": parsed, "tokens_used": tokens}, ensure_ascii=False),
                    )
                return ModelResponse(
                    content=text,
                    parsed=parsed,
                    mode="llm",
                    model_name=f"{provider}:{model_name}",
                    tokens_used=tokens,
                    latency_ms=round((time.perf_counter() - t0) * 1000.0, 2),
                )
            except Exception as exc:
                errors.append(f"{provider}:{type(exc).__name__}")
                if isinstance(exc, (httpx.ConnectError, httpx.ConnectTimeout)) or (
                    isinstance(exc, httpx.HTTPStatusError) and exc.response.status_code in (401, 402, 403)
                ):
                    self._cooldown_until[provider] = time.monotonic() + self.cooldown_seconds

        return ModelResponse(
            mode="fallback",
            fallback_reason="; ".join(errors)[:160],
            latency_ms=round((time.perf_counter() - t0) * 1000.0, 2),
        )
