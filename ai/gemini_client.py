"""Direct HTTPS Google Gemini API client with multi-turn support and graceful error handling."""

from __future__ import annotations

from dataclasses import dataclass
import json
import logging
import socket
import ssl
from typing import Callable, Dict, List, Optional
from urllib import error, request

from ai.conversation import ConversationTurn

logger = logging.getLogger("jarvis.ai")

GEMINI_API_BASE = "https://generativelanguage.googleapis.com/v1beta/models"
DEFAULT_GEMINI_MODEL = "gemini-2.5-flash"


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
    ) -> None:
        self._api_key_provider = api_key_provider
        self.model = (model or DEFAULT_GEMINI_MODEL).strip()
        self.timeout_seconds = timeout_seconds
        self._transport = transport or self._default_https_post

    @staticmethod
    def build_endpoint(model: str) -> str:
        safe_model = (model or DEFAULT_GEMINI_MODEL).strip()
        return f"{GEMINI_API_BASE}/{safe_model}:generateContent"

    @staticmethod
    def build_payload(
        prompt: str,
        system_instruction: str = "",
        history: Optional[List[ConversationTurn]] = None,
        temperature: float = 0.6,
        max_output_tokens: int = 1024,
        json_mode: bool = False,
    ) -> Dict[str, object]:
        contents: List[Dict[str, object]] = []
        if history:
            for turn in history:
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
    ) -> GeminiResponse:
        api_key = (self._api_key_provider() or "").strip()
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
        payload = self.build_payload(
            prompt=prompt,
            system_instruction=system_instruction,
            history=history,
            temperature=temperature,
            max_output_tokens=max_output_tokens,
            json_mode=json_mode,
        )

        try:
            status, body = self._transport(url, headers, payload, self.timeout_seconds)
        except socket.timeout:
            logger.warning("Gemini request timed out after %.1fs", self.timeout_seconds)
            return GeminiResponse(ok=False, text="", error_message="Gemini request timed out. Please try again.")
        except error.URLError as url_err:
            logger.warning("Network error reaching Gemini: %s", url_err.reason)
            return GeminiResponse(
                ok=False,
                text="",
                error_message="Unable to reach Gemini. Check your internet connection.",
            )
        except Exception as exc:
            logger.exception("Unexpected Gemini client failure")
            return GeminiResponse(ok=False, text="", error_message=f"AI request failed: {exc}")

        if 200 <= status < 300:
            try:
                text = self.parse_response_text(body)
            except Exception:
                return GeminiResponse(
                    ok=False,
                    text="",
                    status_code=status,
                    error_message="Gemini returned malformed JSON.",
                )
            if not text:
                return GeminiResponse(
                    ok=False,
                    text="",
                    status_code=status,
                    error_message="Gemini returned an empty response.",
                )
            return GeminiResponse(ok=True, text=text, status_code=status)

        detail = self.extract_error_detail(body)
        logger.warning("Gemini HTTP %s: %s", status, detail)
        if status in (401, 403):
            msg = "Gemini API key was rejected. Please verify your API key in Settings."
        elif status == 429:
            msg = "Gemini rate limit reached. Please wait a moment and try again."
        else:
            msg = f"Gemini API error ({status}): {detail}"
        return GeminiResponse(ok=False, text="", status_code=status, error_message=msg)
