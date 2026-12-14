from typing import Literal

from pydantic import BaseModel


class HealthResponse(BaseModel):
    status: Literal["ok"]
    service: str
    version: str


class RootResponse(BaseModel):
    status: Literal["ready"]
    service: str
    health_url: str
    docs_url: str
