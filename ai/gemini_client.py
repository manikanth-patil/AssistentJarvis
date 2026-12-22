"""Direct HTTPS Google Gemini API client with multi-turn support and graceful error handling."""

from __future__ import annotations

from dataclasses import dataclass
import base64
import json
import logging
import socket
import ssl
import time
from typing import Any, Callable, Dict, List, Optional, Union
from urllib import error, request

from ai.conversation import ConversationTurn

logger = logging.getLogger("jarvis.ai")

GEMINI_API_BASE = "https://generativelanguage.googleapis.com/v1beta/models"
DEFAULT_GEMINI_MODEL = "gemini-3.5-flash-lite"
_TRANSIENT_HTTP_CODES = {429, 500, 502, 503, 504}


@dataclass
class GeminiResponse:
    ok: bool
    text: str
    error_message: Optional[str] = None
    status_code: Optional[int] = None


class GeminiClient:
    """Communicates with Google Gemini REST API over HTTPS."""

    def __init__(
        self,
        api_key_provider: Callable[[], Optional[str]],
        model: str = DEFAULT_GEMINI_MODEL,
        timeout_seconds: float = 30.0,
        transport: Optional[Callable[[str, dict, dict, float], tuple[int, str]]] = None,
        max_retries: int = 2,
        retry_backoff_seconds: float = 0.8,
        sleep_fn: Callable[[float], None] = time.sleep,
    ) -> None:
        self._api_key_provider = api_key_provider
        self.model = (model or DEFAULT_GEMINI_MODEL).strip()
        self.timeout_seconds = max(1.0, float(timeout_seconds))
        self._transport = transport or self._default_https_post
        self.max_retries = max(0, min(4, int(max_retries)))
        self.retry_backoff_seconds = max(0.0, float(retry_backoff_seconds))
        self._sleep = sleep_fn

    @staticmethod
    def build_endpoint(model: str) -> str:
        safe_model = (model or DEFAULT_GEMINI_MODEL).strip()
        if safe_model.startswith("models/"):
            safe_model = safe_model[len("models/") :]
        return f"{GEMINI_API_BASE}/{safe_model}:generateContent"

    @staticmethod
    def build_payload(
        prompt: str,
        system_instruction: str = "",
        history: Optional[List[Union[ConversationTurn, Dict[str, Any]]]] = None,
        temperature: float = 0.6,
        max_output_tokens: int = 1024,
        json_mode: bool = False,
    ) -> Dict[str, object]:
        contents: List[Dict[str, object]] = []
        if history:
            for turn in history:
                if isinstance(turn, dict):
                    raw_role = str(turn.get("role", "user")).strip().lower()
                    role = "model" if raw_role in {"assistant", "model"} else "user"
                    if isinstance(turn.get("parts"), list):
                        contents.append({"role": role, "parts": turn["parts"]})
                    elif "content" in turn:
                        contents.append({"role": role, "parts": [{"text": str(turn["content"])}]})
                else:
                    role = "model" if turn.role == "assistant" else "user"
                    contents.append({"role": role, "parts": [{"text": turn.content}]})
        contents.append({"role": "user", "parts": [{"text": prompt}]})

        gen_cfg: Dict[str, object] = {
            "temperature": temperature,
            "maxOutputTokens": max_output_tokens,
        }
        if json_mode:
            gen_cfg["responseMimeType"] = "application/json"

        payload: Dict[str, object] = {
            "contents": contents,
            "generationConfig": gen_cfg,
        }
        if system_instruction.strip():
            payload["systemInstruction"] = {
                "parts": [{"text": system_instruction.strip()}]
            }
        return payload

    @staticmethod
    def parse_response_text(raw_json: str) -> Optional[str]:
        data = json.loads(raw_json)
        candidates = data.get("candidates") or []
        if not candidates:
            return None
        parts = (candidates[0].get("content") or {}).get("parts") or []
        texts = [p.get("text", "").strip() for p in parts if isinstance(p, dict) and p.get("text")]
        joined = "\n".join(texts).strip()
        return joined or None

    @staticmethod
    def extract_error_detail(raw_body: str) -> str:
        try:
            data = json.loads(raw_body)
            err = data.get("error") or {}
            msg = err.get("message")
            if msg:
                return str(msg)
        except Exception:
            pass
        return raw_body.strip() or "Unknown API error"

    @staticmethod
    def _default_https_post(url: str, headers: dict, body: dict, timeout: float) -> tuple[int, str]:
        if not url.lower().startswith("https://"):
            raise ValueError("Only HTTPS endpoints are allowed for Gemini API calls.")
        ssl_ctx = ssl.create_default_context()
        ssl_ctx.check_hostname = True
        ssl_ctx.verify_mode = ssl.CERT_REQUIRED
        if hasattr(ssl, "TLSVersion"):
            ssl_ctx.minimum_version = ssl.TLSVersion.TLSv1_2

        encoded = json.dumps(body).encode("utf-8")
        req = request.Request(url, data=encoded, headers=headers, method="POST")
        try:
            with request.urlopen(req, timeout=timeout, context=ssl_ctx) as resp:
                return resp.status, resp.read().decode("utf-8", errors="replace")
        except error.HTTPError as http_err:
            err_body = http_err.read().decode("utf-8", errors="replace") if http_err.fp else str(http_err)
            return http_err.code, err_body

    def generate(
        self,
        prompt: str,
        system_instruction: str = "",
        history: Optional[List[ConversationTurn]] = None,
        temperature: float = 0.6,
        max_output_tokens: int = 1024,
        json_mode: bool = False,
        api_key_override: Optional[str] = None,
    ) -> GeminiResponse:
        payload = self.build_payload(
            prompt=prompt,
            system_instruction=system_instruction,
            history=history,
            temperature=temperature,
            max_output_tokens=max_output_tokens,
            json_mode=json_mode,
        )
        return self._send_with_retries(payload, api_key_override=api_key_override)

    def generate_with_image(
        self,
        prompt: str,
        image_bytes: bytes,
        mime_type: str = "image/png",
        system_instruction: str = "",
        temperature: float = 0.3,
        max_output_tokens: int = 1024,
    ) -> GeminiResponse:
        """Analyze an explicit user-requested image (e.g., on-demand screenshot) over HTTPS."""
        if not image_bytes:
            return GeminiResponse(ok=False, text="", error_message="No image bytes supplied for vision analysis.")
        b64 = base64.b64encode(image_bytes).decode("ascii")
        payload: Dict[str, object] = {
            "contents": [
                {
                    "role": "user",
                    "parts": [
                        {"text": prompt},
                        {"inlineData": {"mimeType": mime_type, "data": b64}},
                    ],
                }
            ],
            "generationConfig": {
                "temperature": temperature,
                "maxOutputTokens": max_output_tokens,
            },
        }
        if system_instruction.strip():
            payload["systemInstruction"] = {"parts": [{"text": system_instruction.strip()}]}
        return self._send_with_retries(payload)

    def _send_with_retries(
        self,
        payload: Dict[str, object],
        api_key_override: Optional[str] = None,
    ) -> GeminiResponse:
        api_key = ((api_key_override if api_key_override is not None else self._api_key_provider()) or "").strip().strip('"').strip("'")
        if not api_key:
            return GeminiResponse(
                ok=False,
                text="",
                error_message="Gemini API key is not configured. Open Settings to enter your key.",
            )

        url = self.build_endpoint(self.model)
        headers = {
            "Content-Type": "application/json; charset=utf-8",
            "Accept": "application/json",
            # Pass key via header so it never appears in URL logs.
            "x-goog-api-key": api_key,
        }

        total_attempts = self.max_retries + 1
        last_status: Optional[int] = None
        last_body: str = ""

        for attempt in range(total_attempts):
            try:
                status, body = self._transport(url, headers, payload, self.timeout_seconds)
            except (socket.timeout, TimeoutError):
                logger.warning("Gemini request timed out (attempt %d/%d, timeout=%.1fs)", attempt + 1, total_attempts, self.timeout_seconds)
                if attempt < self.max_retries:
                    self._sleep(self.retry_backoff_seconds * (2 ** attempt))
                    continue
                return GeminiResponse(ok=False, text="", error_message="Gemini request timed out. Please try again.")
            except error.URLError as url_err:
                if isinstance(url_err.reason, (socket.timeout, TimeoutError)) and attempt < self.max_retries:
                    logger.warning("Gemini URLError timeout (attempt %d/%d); retrying...", attempt + 1, total_attempts)
                    self._sleep(self.retry_backoff_seconds * (2 ** attempt))
                    continue
                logger.warning("Network error reaching Gemini: %s", url_err.reason)
                return GeminiResponse(
                    ok=False,
                    text="",
                    error_message="Unable to reach Gemini. Check your internet connection.",
                )
            except Exception as exc:
                logger.exception("Unexpected Gemini client failure")
                return GeminiResponse(ok=False, text="", error_message=f"AI request failed ({type(exc).__name__}): {exc}")

            if 200 <= status < 300:
                try:
                    text = self.parse_response_text(body)
                except Exception:
                    logger.warning("Gemini returned malformed JSON (status=%s).", status)
                    return GeminiResponse(
                        ok=False,
                        text="",
                        status_code=status,
                        error_message="Gemini returned malformed JSON.",
                    )
                if not text:
                    logger.warning("Gemini returned empty text payload (status=%s).", status)
                    return GeminiResponse(
                        ok=False,
                        text="",
                        status_code=status,
                        error_message="Gemini returned an empty response.",
                    )
                logger.info("Gemini response succeeded (model=%s, status=%s, attempt=%d).", self.model, status, attempt + 1)
                return GeminiResponse(ok=True, text=text, status_code=status)

            last_status = status
            last_body = body
            detail = self.extract_error_detail(body)
            if status in _TRANSIENT_HTTP_CODES and attempt < self.max_retries:
                delay = self.retry_backoff_seconds * (2 ** attempt)
                logger.warning(
                    "Transient Gemini HTTP %s (attempt %d/%d, retrying in %.2fs): %s",
                    status,
                    attempt + 1,
                    total_attempts,
                    delay,
                    detail,
                )
                self._sleep(delay)
                continue
            break

        detail = self.extract_error_detail(last_body)
        logger.warning("Gemini HTTP %s after %d attempt(s): %s", last_status, attempt + 1, detail)
        if last_status in (401, 403):
            msg = "Gemini API key was rejected. Please verify your API key in Settings."
        elif last_status == 429:
            msg = "Gemini rate limit reached after retries. Please wait a moment and try again."
        elif last_status == 503:
            msg = (
                f"Gemini API is temporarily overloaded (HTTP 503) after {attempt + 1} attempts: {detail}. "
                "Local desktop commands continue to work offline."
            )
        else:
            msg = f"Gemini API error ({last_status}): {detail}"
        return GeminiResponse(ok=False, text="", status_code=last_status, error_message=msg)
