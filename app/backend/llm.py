"""Shared helper to run a Strands agent that must return a typed (Pydantic) result."""
from pydantic import BaseModel

from services.aws import session


def run_structured(system_prompt: str, prompt: str, output_model: type[BaseModel],
                   model_id: str, max_tokens: int = 4000, temperature: float | None = 0.0) -> tuple[BaseModel, dict]:
    """Returns (typed_result, usage) where usage = {'inputTokens': .., 'outputTokens': ..}."""
    # Imported here so the Streamlit pages load fast and tests can run without Strands.
    from strands import Agent
    from strands.models import BedrockModel

    if not model_id:
        raise RuntimeError("Model ID missing in .env (HAIKU_MODEL_ID / SONNET_MODEL_ID)")
    config = {"model_id": model_id, "max_tokens": max_tokens}
    if temperature is not None:
        config["temperature"] = temperature
    model = BedrockModel(boto_session=session(), **config)
    agent = Agent(model=model, system_prompt=system_prompt, callback_handler=None)  # None = don't print to terminal
    result = agent(prompt, structured_output_model=output_model)
    if result.structured_output is None:
        raise RuntimeError("The model did not return structured output")
    usage = dict(result.metrics.accumulated_usage or {})
    return result.structured_output, {"inputTokens": usage.get("inputTokens", 0), "outputTokens": usage.get("outputTokens", 0)}
