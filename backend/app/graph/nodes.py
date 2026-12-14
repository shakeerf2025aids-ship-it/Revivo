from app.agents.product_recognition import ProductRecognitionAgent
from app.graph.state import EngineeringIntelligenceState
from app.schemas.product import ProductAnalysisRequest


def build_nodes(agent: ProductRecognitionAgent, model_name: str):
    """Construct modular LangGraph node callables bound to the intelligence agent."""

    def receive_validated_input(state: EngineeringIntelligenceState) -> EngineeringIntelligenceState:
        if not state.get("image_bytes"):
            raise ValueError("Missing validated image bytes in workflow state.")
        if state.get("image_metadata") is None:
            raise ValueError("Missing image metadata in workflow state.")

        request_context = state.get("request_context") or ProductAnalysisRequest()
        steps = list(state.get("workflow_steps") or [])
        steps.append("receive_validated_input")
        return {
            "request_context": request_context,
            "model_used": model_name,
            "workflow_steps": steps,
        }

    def run_gemini_vision_analysis(state: EngineeringIntelligenceState) -> EngineeringIntelligenceState:
        image_metadata = state["image_metadata"]
        request_context = state["request_context"]
        raw_analysis = agent.analyze(
            image_bytes=state["image_bytes"],
            mime_type=image_metadata.content_type,
            request_context=request_context,
        )
        steps = list(state.get("workflow_steps") or [])
        steps.append("run_gemini_vision_analysis")
        return {
            "raw_analysis": raw_analysis,
            "workflow_steps": steps,
        }

    def validate_structured_output(state: EngineeringIntelligenceState) -> EngineeringIntelligenceState:
        steps = list(state.get("workflow_steps") or [])
        steps.append("validate_structured_output")
        validated = agent.build_validated_response(
            payload=state["raw_analysis"],
            image_metadata=state["image_metadata"],
            request_context=state["request_context"],
            workflow_steps=steps,
        )
        return {
            "validated_response": validated,
            "workflow_steps": steps,
        }

    def return_analysis_result(state: EngineeringIntelligenceState) -> EngineeringIntelligenceState:
        steps = list(state.get("workflow_steps") or [])
        steps.append("return_analysis_result")
        validated = state["validated_response"]
        updated_meta = validated.workflow_metadata.model_copy(
            update={"workflow_steps": steps}
        )
        return {
            "validated_response": validated.model_copy(update={"workflow_metadata": updated_meta}),
            "workflow_steps": steps,
        }

    return {
        "receive_validated_input": receive_validated_input,
        "run_gemini_vision_analysis": run_gemini_vision_analysis,
        "validate_structured_output": validate_structured_output,
        "return_analysis_result": return_analysis_result,
    }
