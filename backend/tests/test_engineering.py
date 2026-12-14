import io
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock

from fastapi.testclient import TestClient
from google.genai import errors as genai_errors
import httpx
from PIL import Image
from pydantic import ValidationError

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.api.routes.products import get_vision_service
from app.core.config import Settings, get_settings
from app.graph.workflow import run_product_analysis_workflow
from app.main import app
from app.schemas.product import (
    GeminiVisionAnalysisPayload,
    ProductAnalysisRequest,
    ProductAnalysisResponse,
    UploadedImageMetadata,
)
from app.services.gemini_service import (
    GeminiConfigurationError,
    GeminiRateLimitError,
    GeminiUpstreamError,
    GeminiVisionService,
)


def make_image_bytes(image_format: str = "PNG", size: tuple[int, int] = (120, 90)) -> bytes:
    buf = io.BytesIO()
    img = Image.new("RGB", size, color=(140, 155, 165))
    img.save(buf, format=image_format)
    return buf.getvalue()


def make_sample_gemini_payload(**overrides) -> GeminiVisionAnalysisPayload:
    data = {
        "likely_component_name": "L-shaped mounting bracket",
        "component_type": "Sheet metal bracket",
        "likely_function": "Structural mounting support for fastening two perpendicular surfaces",
        "function_uncertainty": "Exact vehicle mounting load path cannot be confirmed from a single photograph.",
        "geometry_summary": "An L-shaped bent plate with two visible mounting flanges and circular openings.",
        "visible_features": [
            {
                "feature": "90-degree-style bend",
                "description": "Single visible bend joining two flat flange faces.",
                "provenance": "image_observation",
            }
        ],
        "visible_hole_count": 3,
        "hole_count_determinable": True,
        "hole_count_note": "Three circular mounting holes are visible from this angle; rear holes may be occluded.",
        "visible_bends": [
            {
                "feature": "Primary flange bend",
                "description": "Bend transition between horizontal and vertical legs.",
                "provenance": "image_observation",
            }
        ],
        "visible_flanges": [
            {
                "feature": "Base and upright flanges",
                "description": "Two perpendicular planar flange faces.",
                "provenance": "image_observation",
            }
        ],
        "visible_edges": [
            {
                "feature": "Chamfered outer corners",
                "description": "Slightly rounded outer flange corners visible in foreground.",
                "provenance": "image_observation",
            }
        ],
        "visible_cutouts": [],
        "material_visual_appearance": "Matte gray metallic surface appearance without visible painted coating.",
        "material_note": "Visual finish suggests a metallic part, but alloy or grade cannot be determined from an image.",
        "unknown_dimensions": [
            {
                "name": "Plate thickness",
                "reason": "Single uncalibrated photo provides no scale reference.",
                "required_measurement": "Caliper measurement across flange edge.",
            }
        ],
        "engineering_observations": [
            {
                "category": "observation",
                "statement": "Three through-holes appear distributed across the visible flange faces.",
                "basis": "Direct visual inspection of visible faces.",
                "provenance": "image_observation",
            },
            {
                "category": "engineering_consideration",
                "statement": "Bend radius and hole-to-edge clearance would require physical measurement before CAD redesign.",
                "basis": "Standard sheet-metal engineering practice.",
                "provenance": "estimated",
            },
        ],
        "image_analysis_limitations": [
            "Rear faces and underside contact geometry are occluded in this single view."
        ],
        "confidence_level": "medium",
        "confidence_score": 0.72,
        "uncertainty_summary": "Component geometry class is clear, while dimensions, tolerances, and material grade remain unknown.",
    }
    data.update(overrides)
    return GeminiVisionAnalysisPayload.model_validate(data)


class MockVisionService:
    def __init__(self, payload: GeminiVisionAnalysisPayload | None = None, model_name: str = "gemini-2.5-flash") -> None:
        self.model_name = model_name
        self.payload = payload or make_sample_gemini_payload()
        self.calls: list[dict] = []

    def analyze_product_image(
        self,
        image_bytes: bytes,
        mime_type: str,
        request_context: ProductAnalysisRequest,
    ) -> GeminiVisionAnalysisPayload:
        self.calls.append(
            {
                "byte_len": len(image_bytes),
                "mime_type": mime_type,
                "request_context": request_context,
            }
        )
        return self.payload


class ProductAnalysisBackendTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp_dir = tempfile.TemporaryDirectory()
        self.test_settings = Settings(
            google_api_key="dummy-test-key",
            gemini_model="gemini-2.5-flash",
            max_upload_size_bytes=10 * 1024 * 1024,
            temp_storage_dir=Path(self.temp_dir.name),
        )
        app.dependency_overrides[get_settings] = lambda: self.test_settings
        self.client = TestClient(app)

    def tearDown(self) -> None:
        app.dependency_overrides.clear()
        self.temp_dir.cleanup()

    def test_valid_png_and_jpeg_analysis_with_mocked_gemini(self) -> None:
        mock_service = MockVisionService()
        app.dependency_overrides[get_vision_service] = lambda: mock_service

        for filename, fmt, mime in [
            ("../../unsafe/path/bracket.png", "PNG", "image/png"),
            ("bracket.jpg", "JPEG", "image/jpeg"),
        ]:
            img_bytes = make_image_bytes(fmt)
            response = self.client.post(
                "/api/products/analyze",
                files={"image": (filename, img_bytes, mime)},
                data={
                    "product_name": "Mounting Bracket",
                    "material": "mild steel",
                    "application": "automotive mounting",
                },
            )
            self.assertEqual(response.status_code, 200, response.text)
            body = response.json()
            validated = ProductAnalysisResponse.model_validate(body)

            self.assertEqual(validated.status, "completed")
            self.assertEqual(validated.image_metadata.image_format, fmt)
            self.assertEqual(validated.material_observations.user_provided_material, "mild steel")
            self.assertEqual(validated.material_observations.user_material_provenance, "user_provided")
            self.assertEqual(validated.material_observations.visual_provenance, "image_observation")
            self.assertFalse(validated.material_observations.exact_grade_verified)
            self.assertEqual(validated.application_context.user_provided_application, "automotive mounting")
            self.assertEqual(validated.application_context.user_application_provenance, "user_provided")
            self.assertEqual(validated.known_dimensions, [])
            self.assertFalse(validated.confidence_and_limitations.manufacturing_ready)
            self.assertFalse(validated.confidence_and_limitations.structural_safety_verified)
            self.assertFalse(validated.workflow_metadata.multi_agent_complete)
            self.assertEqual(
                validated.workflow_metadata.workflow_steps,
                [
                    "receive_validated_input",
                    "run_gemini_vision_analysis",
                    "validate_structured_output",
                    "return_analysis_result",
                ],
            )
            # Temp storage must remain clean after request finishes.
            self.assertEqual(list(Path(self.temp_dir.name).iterdir()), [])

    def test_unsupported_file_types_rejected(self) -> None:
        mock_service = MockVisionService()
        app.dependency_overrides[get_vision_service] = lambda: mock_service

        res_3d = self.client.post(
            "/api/products/analyze",
            files={"image": ("bracket.stl", b"solid bracket\nendsolid", "model/stl")},
        )
        self.assertEqual(res_3d.status_code, 415)
        self.assertIn("3D scan uploads are not supported", res_3d.json()["detail"]["message"])

        res_webp = self.client.post(
            "/api/products/analyze",
            files={"image": ("bracket.webp", b"RIFF0000WEBP", "image/webp")},
        )
        self.assertEqual(res_webp.status_code, 415)

        res_mismatch = self.client.post(
            "/api/products/analyze",
            files={"image": ("bracket.png", make_image_bytes("JPEG"), "image/png")},
        )
        self.assertEqual(res_mismatch.status_code, 400)
        self.assertEqual(list(Path(self.temp_dir.name).iterdir()), [])

    def test_corrupted_image_rejected_and_temp_cleaned(self) -> None:
        mock_service = MockVisionService()
        app.dependency_overrides[get_vision_service] = lambda: mock_service

        corrupted = self.client.post(
            "/api/products/analyze",
            files={"image": ("broken.png", b"not-a-real-png-payload", "image/png")},
        )
        self.assertEqual(corrupted.status_code, 400)
        self.assertEqual(corrupted.json()["detail"]["code"], "corrupted_image")

        valid_jpeg = make_image_bytes("JPEG")
        truncated_jpeg = valid_jpeg[: len(valid_jpeg) // 3]
        truncated = self.client.post(
            "/api/products/analyze",
            files={"image": ("truncated.jpg", truncated_jpeg, "image/jpeg")},
        )
        self.assertEqual(truncated.status_code, 400)
        self.assertEqual(list(Path(self.temp_dir.name).iterdir()), [])

    def test_oversized_upload_rejected(self) -> None:
        small_limit_settings = Settings(
            google_api_key="dummy-test-key",
            gemini_model="gemini-2.5-flash",
            max_upload_size_bytes=1024,  # 1 KB limit for test speed
            temp_storage_dir=Path(self.temp_dir.name),
        )
        app.dependency_overrides[get_settings] = lambda: small_limit_settings
        app.dependency_overrides[get_vision_service] = lambda: MockVisionService()

        oversized_bytes = b"\x00" * 2048
        res = self.client.post(
            "/api/products/analyze",
            files={"image": ("big.png", oversized_bytes, "image/png")},
        )
        self.assertEqual(res.status_code, 413)
        self.assertEqual(res.json()["detail"]["code"], "file_too_large")
        self.assertEqual(list(Path(self.temp_dir.name).iterdir()), [])

    def test_pydantic_response_validation_rejects_invalid_provenance(self) -> None:
        with self.assertRaises(ValidationError):
            ProductAnalysisResponse.model_validate(
                {
                    "image_metadata": {
                        "content_type": "image/png",
                        "image_format": "PNG",
                        "width_px": 100,
                        "height_px": 100,
                        "size_bytes": 500,
                    },
                    "component_identification": {
                        "likely_component_name": "Bracket",
                        "component_type": "Mounting bracket",
                        "provenance": "guessed_from_thin_air",
                    },
                }
            )

    def test_langgraph_workflow_with_mocked_gemini_service(self) -> None:
        mock_service = MockVisionService(
            payload=make_sample_gemini_payload(visible_hole_count=4, hole_count_determinable=False)
        )
        img_bytes = make_image_bytes("PNG")
        metadata = UploadedImageMetadata(
            content_type="image/png",
            image_format="PNG",
            width_px=120,
            height_px=90,
            size_bytes=len(img_bytes),
        )
        result = run_product_analysis_workflow(
            image_bytes=img_bytes,
            image_metadata=metadata,
            request_context=ProductAnalysisRequest(material="mild steel"),
            vision_service=mock_service,
            settings=self.test_settings,
        )
        self.assertIsNone(result.visible_geometry.visible_hole_count)
        self.assertFalse(result.visible_geometry.hole_count_determinable)
        self.assertEqual(result.material_observations.user_provided_material, "mild steel")
        self.assertEqual(len(mock_service.calls), 1)

    def test_missing_api_key_returns_503_without_leaking_secrets(self) -> None:
        no_key_settings = Settings(
            google_api_key="",
            gemini_model="gemini-2.5-flash",
            temp_storage_dir=Path(self.temp_dir.name),
        )
        app.dependency_overrides[get_settings] = lambda: no_key_settings
        app.dependency_overrides[get_vision_service] = lambda: GeminiVisionService(settings=no_key_settings)

        res = self.client.post(
            "/api/products/analyze",
            files={"image": ("bracket.png", make_image_bytes("PNG"), "image/png")},
        )
        self.assertEqual(res.status_code, 503)
        self.assertEqual(res.json()["detail"]["code"], "missing_api_key")

    def test_gemini_service_error_mappings(self) -> None:
        img = make_image_bytes("PNG")
        ctx = ProductAnalysisRequest()

        # 1. Invalid API key
        client_invalid = MagicMock()
        client_invalid.models.get.side_effect = genai_errors.ClientError(
            400, {"error": {"message": "API key not valid", "status": "INVALID_ARGUMENT"}}
        )
        svc = GeminiVisionService(settings=self.test_settings, client=client_invalid)
        with self.assertRaises(GeminiConfigurationError) as exc_ctx:
            svc.analyze_product_image(img, "image/png", ctx)
        self.assertEqual(exc_ctx.exception.code, "invalid_api_key")

        # 2. Model unavailable
        client_missing_model = MagicMock()
        client_missing_model.models.get.side_effect = genai_errors.ClientError(
            404, {"error": {"message": "Model not found", "status": "NOT_FOUND"}}
        )
        svc = GeminiVisionService(settings=self.test_settings, client=client_missing_model)
        with self.assertRaises(GeminiConfigurationError) as exc_ctx:
            svc.analyze_product_image(img, "image/png", ctx)
        self.assertEqual(exc_ctx.exception.code, "model_unavailable")

        # 3. Quota exceeded
        client_quota = MagicMock()
        client_quota.models.get.return_value = MagicMock(supported_actions=["generateContent"])
        client_quota.models.generate_content.side_effect = genai_errors.ClientError(
            429, {"error": {"message": "Quota exceeded", "status": "RESOURCE_EXHAUSTED"}}
        )
        svc = GeminiVisionService(settings=self.test_settings, client=client_quota)
        with self.assertRaises(GeminiRateLimitError) as exc_ctx:
            svc.analyze_product_image(img, "image/png", ctx)
        self.assertEqual(exc_ctx.exception.status_code, 429)

        # 4. Network failure
        client_net = MagicMock()
        client_net.models.get.return_value = MagicMock(supported_actions=["generateContent"])
        client_net.models.generate_content.side_effect = httpx.ConnectError("Connection failed")
        svc = GeminiVisionService(settings=self.test_settings, client=client_net)
        with self.assertRaises(GeminiUpstreamError) as exc_ctx:
            svc.analyze_product_image(img, "image/png", ctx)
        self.assertEqual(exc_ctx.exception.code, "network_failure")

        # 5. Empty response
        client_empty = MagicMock()
        client_empty.models.get.return_value = MagicMock(supported_actions=["generateContent"])
        client_empty.models.generate_content.return_value = MagicMock(text="   ")
        svc = GeminiVisionService(settings=self.test_settings, client=client_empty)
        with self.assertRaises(GeminiUpstreamError) as exc_ctx:
            svc.analyze_product_image(img, "image/png", ctx)
        self.assertEqual(exc_ctx.exception.code, "empty_response")

        # 6. Invalid JSON
        client_bad_json = MagicMock()
        client_bad_json.models.get.return_value = MagicMock(supported_actions=["generateContent"])
        client_bad_json.models.generate_content.return_value = MagicMock(text="{not valid json")
        svc = GeminiVisionService(settings=self.test_settings, client=client_bad_json)
        with self.assertRaises(GeminiUpstreamError) as exc_ctx:
            svc.analyze_product_image(img, "image/png", ctx)
        self.assertEqual(exc_ctx.exception.code, "invalid_json")

        # 7. Pydantic validation failure on Gemini output
        client_bad_schema = MagicMock()
        client_bad_schema.models.get.return_value = MagicMock(supported_actions=["generateContent"])
        client_bad_schema.models.generate_content.return_value = MagicMock(
            text=json.dumps({"likely_component_name": "Bracket"})
        )
        svc = GeminiVisionService(settings=self.test_settings, client=client_bad_schema)
        with self.assertRaises(GeminiUpstreamError) as exc_ctx:
            svc.analyze_product_image(img, "image/png", ctx)
        self.assertEqual(exc_ctx.exception.code, "schema_validation_failed")


if __name__ == "__main__":
    unittest.main()
