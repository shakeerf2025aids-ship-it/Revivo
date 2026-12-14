import hashlib
import io
import json
import time
from typing import Any, Protocol

import httpx
from google import genai
from google.genai import errors as genai_errors
from google.genai import types
from PIL import Image
from pydantic import ValidationError

from app.core.config import Settings, get_settings
from app.core.logging import get_logger
from app.schemas.product import GeminiVisionAnalysisPayload, ProductAnalysisRequest


logger = get_logger(__name__)

# Cache verified (api_key_sha256, model_name) pairs to avoid an extra network round-trip per request.
_VERIFIED_MODELS_CACHE: set[tuple[str, str]] = set()
MAX_GEMINI_VISION_EDGE_PX = 1600

ENGINEERING_VISION_SYSTEM_INSTRUCTION = """
You are the RIVIVO Engineering Intelligence Agent (Phase 4: single-image visual product understanding).
Analyze the provided product image carefully and return ONLY valid JSON matching the requested schema.

Mandatory engineering accuracy rules:
1. Report ONLY what is visually observable in this single 2D image.
2. NEVER invent or guess physical dimensions (e.g., mm, cm, inches), manufacturing tolerances, loads, boundary conditions, FEM results, or safety factors.
3. A single product image without a known scale or calibration cannot establish physical dimensions. Put unmeasured dimensions (overall length, width, height, wall/plate thickness, hole diameters, bend radii, flange widths, hole center distances) in unknown_dimensions with clear reasons.
4. Hidden faces, rear geometry, blind features, internal walls, and obscured edges MUST be marked unknown / noted as limitations.
5. Do NOT claim an exact material grade (e.g., ASTM A36, AISI 1018, 6061-T6) from visual appearance alone. Describe visual surface finish/appearance (e.g., metallic finish, brushed surface, painted coating, surface oxidation) with provenance "image_observation".
6. If the user supplied product name, material, or application metadata, treat it strictly as unverified user context. Never claim user-supplied material or application was verified by computer vision.
7. Set visible_hole_count to an integer and hole_count_determinable=true ONLY when holes can be clearly counted in the visible view. Otherwise set visible_hole_count=null and hole_count_determinable=false.
8. Clearly distinguish direct visual observations (category="observation", provenance="image_observation") from preliminary engineering considerations (category="engineering_consideration", provenance="estimated").
9. Do NOT claim the component is manufacturing-ready or structurally safe.
""".strip()


class GeminiServiceError(Exception):
    """Base error for Gemini integration failures with safe HTTP mapping."""

    def __init__(self, message: str, status_code: int = 502, code: str = "gemini_error") -> None:
        super().__init__(message)
        self.message = message
        self.status_code = status_code
        self.code = code


class GeminiConfigurationError(GeminiServiceError):
    """Raised when the API key is missing/invalid or the configured model is unavailable."""


class GeminiRateLimitError(GeminiServiceError):
    """Raised when Gemini API quota or rate limits are exceeded."""


class GeminiUpstreamError(GeminiServiceError):
    """Raised for network errors, empty responses, invalid JSON, or schema validation failures."""


class VisionAnalyzerProtocol(Protocol):
    model_name: str

    def analyze_product_image(
        self,
        image_bytes: bytes,
        mime_type: str,
        request_context: ProductAnalysisRequest,
    ) -> GeminiVisionAnalysisPayload:
        ...


def build_vision_prompt(request_context: ProductAnalysisRequest) -> str:
    context_lines = [
        "User-supplied metadata (treat strictly as unverified context, not visually verified):",
        f"- Product name: {request_context.product_name or 'Not provided'}",
        f"- Material: {request_context.material or 'Not provided'}",
        f"- Application / intended use: {request_context.application or 'Not provided'}",
    ]
    instructions = """
Analyze the uploaded product image and provide:
- likely_component_name and component_type
- likely_function and function_uncertainty
- geometry_summary and visible_features (bends, flanges, edges, cut-outs, holes)
- visible_hole_count (only if clearly countable, else null), hole_count_determinable, and hole_count_note
- material_visual_appearance and material_note (visual observations only, no exact grade claim)
- unknown_dimensions (dimensions that cannot be determined without physical measurement or calibration)
- engineering_observations (clearly tagged as "observation" with provenance "image_observation" or "engineering_consideration" with provenance "estimated")
- image_analysis_limitations
- confidence_level ("low", "medium", or "high"), confidence_score (0.0 to 1.0), and uncertainty_summary
""".strip()
    return "\n".join(context_lines) + "\n\n" + instructions


def _classify_api_error(exc: genai_errors.APIError, model_name: str) -> GeminiServiceError:
    status_code = getattr(exc, "code", None)
    status_text = str(getattr(exc, "status", "") or "").upper()
    raw_message = str(getattr(exc, "message", "") or "").lower()

    if status_code in (401, 403) or "api_key_invalid" in raw_message or "api key not valid" in raw_message:
        return GeminiConfigurationError(
            "Gemini API key was rejected or lacks permission. Check GOOGLE_API_KEY in backend/.env.",
            status_code=502,
            code="invalid_api_key",
        )

    if status_code == 429 or status_text == "RESOURCE_EXHAUSTED" or "quota" in raw_message:
        return GeminiRateLimitError(
            "Gemini API quota exceeded. Check API billing/quota limits and retry later.",
            status_code=429,
            code="quota_exceeded",
        )

    if status_code == 404 or status_text == "NOT_FOUND":
        return GeminiConfigurationError(
            f"Configured Gemini model '{model_name}' is unavailable to the configured API account.",
            status_code=503,
            code="model_unavailable",
        )

    if status_code == 503 or status_text == "UNAVAILABLE":
        return GeminiUpstreamError(
            "Gemini API is temporarily busy (503). Please retry in a few seconds.",
            status_code=503,
            code="gemini_temporarily_unavailable",
        )

    return GeminiUpstreamError(
        f"Gemini API request failed (status {status_code or 'unknown'}).",
        status_code=502,
        code="gemini_api_error",
    )


class GeminiVisionService:
    """Wrapper around the google-genai SDK for structured product image analysis."""

    def __init__(self, settings: Settings | None = None, client: Any | None = None) -> None:
        self._settings = settings or get_settings()
        self.model_name = (self._settings.gemini_model or "gemini-3.5-flash-lite").strip()
        self._client = client
        self._client_injected = client is not None

    def _get_client(self) -> Any:
        if self._client is not None:
            return self._client

        api_key = (self._settings.google_api_key or "").strip()
        if not api_key:
            raise GeminiConfigurationError(
                "GOOGLE_API_KEY is not configured. Add GOOGLE_API_KEY to backend/.env and restart the backend.",
                status_code=503,
                code="missing_api_key",
            )

        self._client = genai.Client(
            api_key=api_key,
            http_options=types.HttpOptions(timeout=25_000),
        )
        return self._client

    def verify_model_availability(self, client: Any) -> None:
        """Verify that the configured Gemini model exists and supports content generation."""
        api_key = (self._settings.google_api_key or "").strip()
        cache_key: tuple[str, str] | None = None
        if not self._client_injected and api_key:
            key_digest = hashlib.sha256(api_key.encode("utf-8")).hexdigest()[:16]
            cache_key = (key_digest, self.model_name)
            if cache_key in _VERIFIED_MODELS_CACHE:
                return

        try:
            model_info = client.models.get(model=self.model_name)
        except genai_errors.APIError as exc:
            raise _classify_api_error(exc, self.model_name) from exc
        except (httpx.RequestError, TimeoutError, ConnectionError, OSError) as exc:
            raise GeminiUpstreamError(
                "Network error while verifying Gemini model availability.",
                status_code=502,
                code="network_failure",
            ) from exc

        supported_actions = getattr(model_info, "supported_actions", None)
        if supported_actions is not None and "generateContent" not in supported_actions:
            raise GeminiConfigurationError(
                f"Configured model '{self.model_name}' does not support content generation.",
                status_code=503,
                code="model_unavailable",
            )

        if cache_key is not None:
            _VERIFIED_MODELS_CACHE.add(cache_key)

    @staticmethod
    def _prepare_image_for_vision(image_bytes: bytes, mime_type: str) -> tuple[bytes, str]:
        """Downscale very large images for faster Gemini Vision transfer while preserving aspect ratio."""
        try:
            with Image.open(io.BytesIO(image_bytes)) as img:
                max_edge = max(img.size)
                if max_edge <= MAX_GEMINI_VISION_EDGE_PX:
                    return image_bytes, mime_type

                resized = img.copy()
                resized.thumbnail((MAX_GEMINI_VISION_EDGE_PX, MAX_GEMINI_VISION_EDGE_PX), Image.Resampling.LANCZOS)
                out = io.BytesIO()
                fmt = "PNG" if mime_type == "image/png" else "JPEG"
                if fmt == "JPEG" and resized.mode != "RGB":
                    resized = resized.convert("RGB")
                resized.save(out, format=fmt, quality=88 if fmt == "JPEG" else None)
                return out.getvalue(), mime_type
        except Exception:
            return image_bytes, mime_type

    def analyze_product_image(
        self,
        image_bytes: bytes,
        mime_type: str,
        request_context: ProductAnalysisRequest,
    ) -> GeminiVisionAnalysisPayload:
        client = self._get_client()
        self.verify_model_availability(client)

        prompt = build_vision_prompt(request_context)
        vision_bytes, vision_mime = self._prepare_image_for_vision(image_bytes, mime_type)
        image_part = types.Part.from_bytes(data=vision_bytes, mime_type=vision_mime)
        config = types.GenerateContentConfig(
            system_instruction=ENGINEERING_VISION_SYSTEM_INSTRUCTION,
            response_mime_type="application/json",
            response_schema=GeminiVisionAnalysisPayload,
            temperature=0.1,
            max_output_tokens=1600,
        )

        max_attempts = 1 if self._client_injected else 2
        for attempt in range(max_attempts):
            try:
                response = client.models.generate_content(
                    model=self.model_name,
                    contents=[prompt, image_part],
                    config=config,
                )
            except genai_errors.APIError as exc:
                classified = _classify_api_error(exc, self.model_name)
                if classified.code == "gemini_temporarily_unavailable" and attempt + 1 < max_attempts:
                    time.sleep(0.35)
                    continue
                raise classified from exc
            except (httpx.RequestError, TimeoutError, ConnectionError, OSError) as exc:
                raise GeminiUpstreamError(
                    "Network error while calling Gemini Vision API.",
                    status_code=502,
                    code="network_failure",
                ) from exc

            raw_text = getattr(response, "text", None)
            if not raw_text or not str(raw_text).strip():
                if attempt + 1 < max_attempts:
                    time.sleep(0.25)
                    continue
                raise GeminiUpstreamError(
                    "Gemini Vision returned an empty response.",
                    status_code=502,
                    code="empty_response",
                )

            try:
                parsed_json = json.loads(raw_text)
            except json.JSONDecodeError as exc:
                logger.warning("Gemini returned invalid JSON for model %s", self.model_name)
                if attempt + 1 < max_attempts:
                    time.sleep(0.25)
                    continue
                raise GeminiUpstreamError(
                    "Gemini Vision returned invalid JSON.",
                    status_code=502,
                    code="invalid_json",
                ) from exc

            try:
                return GeminiVisionAnalysisPayload.model_validate(parsed_json)
            except ValidationError as exc:
                logger.warning("Gemini JSON failed Pydantic validation for model %s", self.model_name)
                if attempt + 1 < max_attempts:
                    time.sleep(0.25)
                    continue
                raise GeminiUpstreamError(
                    "Gemini Vision response did not match the expected engineering schema.",
                    status_code=502,
                    code="schema_validation_failed",
                ) from exc

        raise GeminiUpstreamError(
            "Gemini Vision request failed after retry.",
            status_code=502,
            code="gemini_api_error",
        )
