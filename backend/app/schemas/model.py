from pydantic import BaseModel

from app.llm.capabilities import ModelCapabilities, ModelEntry


class ModelCapabilitiesResponse(BaseModel):
    provider: str
    model: str
    capabilities: ModelCapabilities


class ModelListResponse(BaseModel):
    provider: str
    models: list[ModelEntry]
