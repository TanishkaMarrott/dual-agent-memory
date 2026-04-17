from __future__ import annotations

from datetime import datetime
from enum import Enum
from typing import Optional

from pydantic import BaseModel, Field


class ResourceType(str, Enum):
    EC2 = "ec2"
    S3 = "s3"
    RDS = "rds"
    LAMBDA = "lambda"


class ResourceState(str, Enum):
    RUNNING = "running"
    STOPPED = "stopped"
    AVAILABLE = "available"
    IDLE = "idle"


class AWSResource(BaseModel):
    resource_id: str
    resource_type: ResourceType
    region: str
    state: ResourceState
    monthly_cost_usd: float
    last_used: Optional[datetime] = None
    tags: dict[str, str] = Field(default_factory=dict)
    metadata: dict = Field(default_factory=dict)

    def to_fact(self) -> str:
        """Formats resource as a plain-language fact for Hindsight retain."""
        last_used_str = self.last_used.strftime("%Y-%m-%d") if self.last_used else "unknown"
        return (
            f"{self.resource_type.upper()} resource {self.resource_id} in {self.region} "
            f"is {self.state}. Estimated monthly cost: ${self.monthly_cost_usd:.2f}. "
            f"Last used: {last_used_str}. Tags: {self.tags or 'none'}."
        )


class Recommendation(BaseModel):
    resource_id: str
    resource_type: ResourceType
    action: str
    reason: str
    estimated_monthly_saving_usd: float
    priority: str  # high / medium / low

    def to_fact(self) -> str:
        """Formats recommendation as experience fact for Hindsight retain."""
        return (
            f"Recommended action for {self.resource_type.upper()} {self.resource_id}: "
            f"{self.action}. Reason: {self.reason}. "
            f"Priority: {self.priority}. "
            f"Estimated saving: ${self.estimated_monthly_saving_usd:.2f}/month."
        )


class ScanResult(BaseModel):
    scanned_at: datetime = Field(default_factory=datetime.utcnow)
    resources: list[AWSResource] = Field(default_factory=list)
    total_monthly_cost_usd: float = 0.0
    regions_scanned: list[str] = Field(default_factory=list)


class RecommendationResult(BaseModel):
    generated_at: datetime = Field(default_factory=datetime.utcnow)
    recommendations: list[Recommendation] = Field(default_factory=list)
    total_potential_saving_usd: float = 0.0
    summary: str = ""
