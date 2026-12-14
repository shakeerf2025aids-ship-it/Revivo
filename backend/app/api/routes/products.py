from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from pydantic import ValidationError
from starlette.concurrency import run_in_threadpool

from app.core.config import Settings, get_settings
from app.core.logging import get_logger
from app.graph.workflow import run_product_analysis_workflow
from app.schemas.product import ProductAnalysisRequest, ProductAnalysisResponse
from app.services.gemini_service import (
    GeminiServiceError,
    GeminiVisionService,
    VisionAnalyzerProtocol,
)
from app.services.image_service import validate_and_load_product_image
from app.utils.file_validation import FileValidationError


logger = get_logger(__name__)

router = APIRouter(prefix="/api/products", tags=["products"])


def get_vision_service(settings: Settings = Depends(get_settings)) -> VisionAnalyzerProtocol:
    return GeminiVisionService(settings=settings)


@router.post("/analyze", response_model=ProductAnalysisResponse)
async def analyze_product_image(
    image: UploadFile = File(..., description="Product image (JPG, JPEG, or PNG, max 10 MB)."),
    product_name: str | None = Form(default=None),
    material: str | None = Form(default=None),
    application: str | None = Form(default=None),
    settings: Settings = Depends(get_settings),
    vision_service: VisionAnalyzerProtocol = Depends(get_vision_service),
) -> ProductAnalysisResponse:
    try:
        request_context = ProductAnalysisRequest(
            product_name=product_name,
            material=material,
            application=application,
        )
    except ValidationError as exc:
        raise HTTPException(
            status_code=422,
            detail={
                "code": "invalid_request_metadata",
                "message": "Provided product metadata is invalid or exceeds length limits.",
            },
        ) from exc

    try:
        validated_image = await validate_and_load_product_image(image, settings)
        return await run_in_threadpool(
            run_product_analysis_workflow,
            image_bytes=validated_image.image_bytes,
            image_metadata=validated_image.to_metadata(),
            request_context=request_context,
            vision_service=vision_service,
            settings=settings,
        )
    except FileValidationError as exc:
        raise HTTPException(
            status_code=exc.status_code,
            detail={"code": exc.code, "message": exc.message},
        ) from exc
    except GeminiServiceError as exc:
        raise HTTPException(
            status_code=exc.status_code,
            detail={"code": exc.code, "message": exc.message},
        ) from exc
    except Exception as exc:
        logger.exception("Unexpected failure during product image analysis.")
        raise HTTPException(
            status_code=500,
            detail={
                "code": "analysis_failed",
                "message": "An unexpected error occurred while analyzing the product image.",
            },
        ) from exc
