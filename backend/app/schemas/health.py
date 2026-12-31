from typing import Literal

from pydantic import BaseModel


class ApplicationInfo(BaseModel):
    name: str
    version: str
    description: str = "AI-powered integration observability platform"


class Liveness(BaseModel):
    status: Literal["alive"] = "alive"


class DatabaseStatus(BaseModel):
    status: Literal["connected", "disconnected"]


class Readiness(BaseModel):
    status: Literal["ready", "not_ready"]
    database: Literal["connected", "disconnected"]


class AIStatus(BaseModel):
    provider: Literal["gemini"]
    configured: bool
    connectivity: Literal["not_checked"] = "not_checked"


class SystemStatus(BaseModel):
    application: str
    version: str
    environment: str
    database: DatabaseStatus
    ai: AIStatus
