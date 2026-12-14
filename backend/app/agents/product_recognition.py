from app.schemas.engineering import (
    ApplicationContext,
    ConfidenceAndLimitations,
    EngineeringObservation,
    MaterialObservation,
)
from app.schemas.geometry import (
    GeometryFeature,
    KnownDimension,
    UnknownDimension,
    VisibleGeometryObservations,
)
from app.schemas.product import (
    AnalysisWorkflowMetadata,
    ComponentIdentification,
    GeminiVisionAnalysisPayload,
    ProductAnalysisRequest,
    ProductAnalysisResponse,
    UploadedImageMetadata,
)
from app.services.gemini_service import VisionAnalyzerProtocol


MANDATORY_LIMITATIONS = [
    "Single 2D image without known scale calibration cannot establish physical dimensions or tolerances.",
    "Occluded or rear faces and hidden internal geometry cannot be observed and remain unknown.",
    "Visual surface appearance cannot verify exact material grade or mechanical properties.",
    "This visual analysis is not manufacturing-ready and does not verify structural safety.",
]

DEFAULT_UNKNOWN_DIMENSIONS = [
    UnknownDimension(
        name="Overall physical dimensions (length, width, height)",
        reason="No physical scale reference or calibration target is present in the image.",
        required_measurement="Direct caliper/micrometer measurement or calibrated reference scan.",
    ),
    UnknownDimension(
        name="Wall or plate thickness",
        reason="Thickness cannot be accurately measured from an uncalibrated 2D photograph.",
        required_measurement="Direct thickness measurement.",
    ),
]


def _normalize_geometry_features(items: list[GeometryFeature]) -> list[GeometryFeature]:
    return [
        GeometryFeature(
            feature=item.feature.strip(),
            description=item.description.strip(),
            provenance="image_observation",
        )
        for item in items
    ]


class ProductRecognitionAgent:
    """First working Engineering Intelligence Agent for single-image product understanding."""

    agent_name = "EngineeringIntelligenceAgent"

    def __init__(self, vision_service: VisionAnalyzerProtocol) -> None:
        self._vision_service = vision_service

    def analyze(
        self,
        image_bytes: bytes,
        mime_type: str,
        request_context: ProductAnalysisRequest,
    ) -> GeminiVisionAnalysisPayload:
        return self._vision_service.analyze_product_image(
            image_bytes=image_bytes,
            mime_type=mime_type,
            request_context=request_context,
        )

    def build_validated_response(
        self,
        payload: GeminiVisionAnalysisPayload,
        image_metadata: UploadedImageMetadata,
        request_context: ProductAnalysisRequest,
        workflow_steps: list[str],
    ) -> ProductAnalysisResponse:
        visible_hole_count = payload.visible_hole_count if payload.hole_count_determinable else None

        unknown_dimensions = list(payload.unknown_dimensions)
        if not unknown_dimensions:
            unknown_dimensions = list(DEFAULT_UNKNOWN_DIMENSIONS)

        limitations = [item.strip() for item in payload.image_analysis_limitations if item.strip()]
        existing_lower = {item.lower() for item in limitations}
        for mandatory in MANDATORY_LIMITATIONS:
            if mandatory.lower() not in existing_lower:
                limitations.append(mandatory)

        observations = list(payload.engineering_observations)
        if request_context.material:
            observations.append(
                EngineeringObservation(
                    category="observation",
                    statement=f"User reported material context: {request_context.material}.",
                    basis="Supplied in upload metadata; not verified by computer vision.",
                    provenance="user_provided",
                )
            )
        if request_context.application:
            observations.append(
                EngineeringObservation(
                    category="observation",
                    statement=f"User reported intended application: {request_context.application}.",
                    basis="Supplied in upload metadata; not verified by computer vision.",
                    provenance="user_provided",
                )
            )

        # Phase 4 has no physical measurement inputs or CAD calibration, so known_dimensions remains empty
        # unless independently measured or explicitly supplied as numeric dimensions in future phases.
        known_dimensions: list[KnownDimension] = []

        material_note = payload.material_note.strip()
        if request_context.material:
            material_note = (
                f"{material_note} User supplied '{request_context.material}' as unverified context; "
                "visual inspection cannot confirm exact alloy or material grade."
            )

        return ProductAnalysisResponse.model_validate(
            {
                "status": "completed",
                "image_metadata": image_metadata,
                "component_identification": ComponentIdentification(
                    likely_component_name=payload.likely_component_name.strip(),
                    component_type=payload.component_type.strip(),
                    provenance="image_observation",
                    user_provided_name=request_context.product_name,
                    user_name_provenance="user_provided" if request_context.product_name else None,
                ),
                "visible_geometry": VisibleGeometryObservations(
                    summary=payload.geometry_summary.strip(),
                    features=_normalize_geometry_features(payload.visible_features),
                    visible_hole_count=visible_hole_count,
                    hole_count_determinable=payload.hole_count_determinable and visible_hole_count is not None,
                    hole_count_note=payload.hole_count_note.strip(),
                    visible_bends=_normalize_geometry_features(payload.visible_bends),
                    visible_flanges=_normalize_geometry_features(payload.visible_flanges),
                    visible_edges=_normalize_geometry_features(payload.visible_edges),
                    visible_cutouts=_normalize_geometry_features(payload.visible_cutouts),
                    hidden_geometry_unknown=True,
                    provenance="image_observation",
                ),
                "material_observations": MaterialObservation(
                    visual_appearance=payload.material_visual_appearance.strip(),
                    visual_provenance="image_observation",
                    exact_grade_verified=False,
                    user_provided_material=request_context.material,
                    user_material_provenance="user_provided" if request_context.material else None,
                    note=material_note,
                ),
                "application_context": ApplicationContext(
                    likely_function=payload.likely_function.strip(),
                    function_uncertainty=payload.function_uncertainty.strip(),
                    function_provenance="estimated",
                    user_provided_application=request_context.application,
                    user_application_provenance="user_provided" if request_context.application else None,
                ),
                "known_dimensions": known_dimensions,
                "unknown_dimensions": unknown_dimensions,
                "engineering_observations": observations,
                "confidence_and_limitations": ConfidenceAndLimitations(
                    confidence_level=payload.confidence_level,
                    confidence_score=payload.confidence_score,
                    uncertainty_summary=payload.uncertainty_summary.strip(),
                    image_analysis_limitations=limitations,
                    manufacturing_ready=False,
                    structural_safety_verified=False,
                ),
                "workflow_metadata": AnalysisWorkflowMetadata(
                    agent_name=self.agent_name,
                    model_used=self._vision_service.model_name,
                    workflow_steps=workflow_steps,
                    multi_agent_complete=False,
                ),
            }
        )
