from langgraph.graph import END, START, StateGraph

from app.agents.product_recognition import ProductRecognitionAgent
from app.core.config import Settings, get_settings
from app.graph.nodes import build_nodes
from app.graph.state import EngineeringIntelligenceState
from app.schemas.product import (
    ProductAnalysisRequest,
    ProductAnalysisResponse,
    UploadedImageMetadata,
)
from app.services.gemini_service import GeminiVisionService, VisionAnalyzerProtocol


def build_engineering_intelligence_graph(
    vision_service: VisionAnalyzerProtocol | None = None,
    settings: Settings | None = None,
):
    """
    Build and compile the Phase 4 single-agent LangGraph workflow.

    Future engineering phases (dimensional analysis, redesign, CAD generation, validation)
    can be appended as modular nodes after `validate_structured_output`.
    """
    active_settings = settings or get_settings()
    service = vision_service or GeminiVisionService(settings=active_settings)
    agent = ProductRecognitionAgent(vision_service=service)
    nodes = build_nodes(agent=agent, model_name=service.model_name)

    graph = StateGraph(EngineeringIntelligenceState)
    graph.add_node("receive_validated_input", nodes["receive_validated_input"])
    graph.add_node("run_gemini_vision_analysis", nodes["run_gemini_vision_analysis"])
    graph.add_node("validate_structured_output", nodes["validate_structured_output"])
    graph.add_node("return_analysis_result", nodes["return_analysis_result"])

    graph.add_edge(START, "receive_validated_input")
    graph.add_edge("receive_validated_input", "run_gemini_vision_analysis")
    graph.add_edge("run_gemini_vision_analysis", "validate_structured_output")
    graph.add_edge("validate_structured_output", "return_analysis_result")
    graph.add_edge("return_analysis_result", END)

    return graph.compile()


def run_product_analysis_workflow(
    image_bytes: bytes,
    image_metadata: UploadedImageMetadata,
    request_context: ProductAnalysisRequest,
    vision_service: VisionAnalyzerProtocol | None = None,
    settings: Settings | None = None,
) -> ProductAnalysisResponse:
    """Execute the compiled LangGraph workflow and return the validated analysis response."""
    compiled = build_engineering_intelligence_graph(
        vision_service=vision_service,
        settings=settings,
    )
    final_state = compiled.invoke(
        {
            "image_bytes": image_bytes,
            "image_metadata": image_metadata,
            "request_context": request_context,
        }
    )
    return final_state["validated_response"]
