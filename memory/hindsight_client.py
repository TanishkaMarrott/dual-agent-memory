"""
Shared Hindsight memory bank used by both agents.

Both AWS Resource Finder and AWS Recommender read and write
to the same bank_id — this is how they share knowledge across
sessions without being directly coupled.

Operations:
  retain()  — store a fact (world fact or experience fact)
  recall()  — search memories by query
  reflect() — reason over memories with mission + directives
"""

from __future__ import annotations

import os
from typing import Optional

from hindsight_client import Hindsight

BANK_ID = os.getenv("HINDSIGHT_BANK_ID", "aws-cloud-memory")
BASE_URL = os.getenv("HINDSIGHT_BASE_URL", "http://localhost:8888")

# Bank mission — shapes what Hindsight pays attention to during extraction
# and how it reasons during reflect()
BANK_MISSION = (
    "I am a cloud cost intelligence system. "
    "I track AWS resource usage, cost patterns, and idle resource signals. "
    "I prefer concrete cost figures and usage timestamps over vague descriptions. "
    "I flag resources that are running but appear unused as high priority."
)

# Hard rules enforced during reflect() — never violated
BANK_DIRECTIVES = [
    "Never recommend deleting resources without stating the reason clearly.",
    "Always include estimated cost saving in every recommendation.",
    "Flag resources with no activity in 30+ days as cleanup candidates.",
]

# Pre-seeded mental models — consistent answers for common queries
MENTAL_MODELS = [
    {
        "id": "expensive-resources",
        "name": "Most Expensive Resources",
        "source_query": "Which AWS resources are costing the most money?",
    },
    {
        "id": "cleanup-candidates",
        "name": "Cleanup Candidates",
        "source_query": "Which resources look unused, idle, or forgotten and should be cleaned up?",
    },
    {
        "id": "spend-patterns",
        "name": "Spend Patterns",
        "source_query": "What patterns exist in how AWS resources are created and abandoned?",
    },
]


class SharedMemoryBank:
    """
    Wrapper around the Hindsight client scoped to the shared aws-cloud-memory bank.
    Both agents import and use this class — no agent has its own private bank.
    """

    def __init__(self) -> None:
        self.client = Hindsight(base_url=BASE_URL)
        self.bank_id = BANK_ID
        self._initialized = False

    def initialize(self) -> None:
        """
        Create the bank if it doesn't exist, set mission + directives,
        and seed mental models on first run.
        """
        if self._initialized:
            return

        # Auto-creates bank if it doesn't exist
        self.client.create_bank(bank_id=self.bank_id)

        # Configure mission and directives
        self.client.update_bank(
            bank_id=self.bank_id,
            mission=BANK_MISSION,
            directives=BANK_DIRECTIVES,
        )

        # Seed mental models (idempotent — skip if already exist)
        self._seed_mental_models()

        self._initialized = True
        print(f"[Memory] Bank '{self.bank_id}' ready at {BASE_URL}")

    def _seed_mental_models(self) -> None:
        existing = {mm.id for mm in self.client.list_mental_models(bank_id=self.bank_id).items}
        for mm in MENTAL_MODELS:
            if mm["id"] not in existing:
                self.client.create_mental_model(
                    bank_id=self.bank_id,
                    name=mm["name"],
                    source_query=mm["source_query"],
                    id=mm["id"],
                    trigger={"refresh_after_consolidation": True},
                )
                print(f"[Memory] Seeded mental model: {mm['name']}")

    def retain(self, content: str, context: Optional[str] = None) -> None:
        """Store a fact — world fact (from Resource Finder) or experience fact (from Recommender)."""
        self.client.retain(
            bank_id=self.bank_id,
            content=content,
            context=context,
        )

    def recall(self, query: str) -> str:
        """Search memories — returns ranked results as text."""
        result = self.client.recall(bank_id=self.bank_id, query=query)
        return result.text if hasattr(result, "text") else str(result)

    def reflect(self, query: str) -> str:
        """Reason over memories — respects mission, directives, mental models."""
        result = self.client.reflect(bank_id=self.bank_id, query=query)
        return result.text if hasattr(result, "text") else str(result)
