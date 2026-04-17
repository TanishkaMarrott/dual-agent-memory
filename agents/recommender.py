"""
AWS Recommender — Agent 2

Responsibility:
  - Reflect on the shared Hindsight memory bank (populated by the Resource Finder)
  - Generate prioritised cost + cleanup recommendations
  - Retain each recommendation back into the bank as an experience fact
  - Return a structured RecommendationResult

How it works:
  1. Claude receives a system prompt with recommendation instructions
  2. Claude calls memory tools — reflect() and recall() — to read from shared bank
  3. Based on what it reads, Claude generates structured recommendations
  4. Each recommendation is retained as an experience fact in Hindsight
  5. The agent produces a final RecommendationResult summary

Key design: The Recommender never calls AWS directly.
It only reads from memory — everything it knows came from the Resource Finder.
This is the shared memory pattern in action.
"""

from __future__ import annotations

import json
import os
from datetime import datetime

import anthropic
from rich.console import Console
from rich.panel import Panel
from rich.table import Table

from memory.hindsight_client import SharedMemoryBank
from models.schemas import Recommendation, RecommendationResult, ResourceType

console = Console()

SYSTEM_PROMPT = """You are the AWS Recommender — a cloud cost optimisation agent.

You do NOT scan AWS directly. You reason over a shared memory bank populated by the AWS Resource Finder.

Your tools:
  - reflect_on_memory(query): Reason over all retained facts and mental models
  - recall_from_memory(query): Search for specific facts by keyword or concept

Instructions:
1. Use reflect_on_memory to understand the full picture:
   - "What are the most expensive resources?"
   - "Which resources appear unused or idle?"
   - "What patterns exist in resource creation and abandonment?"

2. Based on what you learn, generate specific recommendations. Each must include:
   - resource_id: the exact ID of the resource
   - resource_type: ec2 / s3 / rds / lambda
   - action: what to do (e.g. "Terminate instance", "Delete bucket", "Stop instance", "Delete function")
   - reason: why this action is recommended
   - estimated_monthly_saving_usd: how much this saves
   - priority: high (>$50/month saving), medium ($10-50), low (<$10)

3. Return your final recommendations as a JSON array with this exact structure:
   {"recommendations": [...]}

Be specific. Every recommendation must reference a real resource ID from memory.
"""

# Memory tool definitions — these call Hindsight, not AWS
MEMORY_TOOL_DEFINITIONS = [
    {
        "name": "reflect_on_memory",
        "description": (
            "Reason over the shared Hindsight memory bank. "
            "Uses mental models, observations, and raw facts to produce a synthesised answer. "
            "Use this for questions requiring reasoning across multiple resources."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "query": {
                    "type": "string",
                    "description": "The question to reason over (e.g. 'Which resources are most expensive?')",
                }
            },
            "required": ["query"],
        },
    },
    {
        "name": "recall_from_memory",
        "description": (
            "Search the shared Hindsight memory bank for specific facts. "
            "Use this for targeted lookups by resource ID, service type, or cost."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "query": {
                    "type": "string",
                    "description": "The search query (e.g. 'idle Lambda functions', 'stopped EC2 instances')",
                }
            },
            "required": ["query"],
        },
    },
]


class AWSRecommender:
    def __init__(self, memory: SharedMemoryBank) -> None:
        self.memory = memory
        self.client = anthropic.Anthropic(api_key=os.getenv("ANTHROPIC_API_KEY"))
        self.model = "claude-opus-4-6"

    def run(self) -> RecommendationResult:
        console.print(Panel("[bold magenta]AWS Recommender[/bold magenta] reading shared memory...", expand=False))

        messages = [{"role": "user", "content": "Review the shared memory bank and generate cost optimisation recommendations."}]
        final_recommendations: list[Recommendation] = []

        while True:
            response = self.client.messages.create(
                model=self.model,
                max_tokens=4096,
                system=SYSTEM_PROMPT,
                tools=MEMORY_TOOL_DEFINITIONS,
                messages=messages,
            )

            # Extract final JSON recommendations from text blocks
            for block in response.content:
                if hasattr(block, "text") and block.text:
                    text = block.text.strip()
                    console.print(f"[dim]{text[:200]}...[/dim]" if len(text) > 200 else f"[dim]{text}[/dim]")

                    # Try to parse structured recommendations
                    if '"recommendations"' in text:
                        try:
                            start = text.find("{")
                            end = text.rfind("}") + 1
                            data = json.loads(text[start:end])
                            for rec in data.get("recommendations", []):
                                recommendation = Recommendation(
                                    resource_id=rec["resource_id"],
                                    resource_type=ResourceType(rec["resource_type"]),
                                    action=rec["action"],
                                    reason=rec["reason"],
                                    estimated_monthly_saving_usd=float(rec.get("estimated_monthly_saving_usd", 0)),
                                    priority=rec.get("priority", "medium"),
                                )
                                final_recommendations.append(recommendation)

                                # Retain recommendation as experience fact
                                self.memory.retain(
                                    content=recommendation.to_fact(),
                                    context=f"aws-recommendation-{datetime.utcnow().strftime('%Y-%m-%d')}",
                                )
                        except (json.JSONDecodeError, KeyError, ValueError):
                            pass

            if response.stop_reason == "end_turn":
                break

            # Handle memory tool calls
            if response.stop_reason == "tool_use":
                tool_results = []

                for block in response.content:
                    if block.type != "tool_use":
                        continue

                    tool_name = block.name
                    query = block.input.get("query", "")
                    console.print(f"  [yellow]→ {tool_name}:[/yellow] \"{query}\"")

                    if tool_name == "reflect_on_memory":
                        result = self.memory.reflect(query)
                    elif tool_name == "recall_from_memory":
                        result = self.memory.recall(query)
                    else:
                        result = f"Unknown tool: {tool_name}"

                    console.print(f"  [green]✓[/green] Memory responded ({len(result)} chars)")

                    tool_results.append({
                        "type": "tool_result",
                        "tool_use_id": block.id,
                        "content": result,
                    })

                messages.append({"role": "assistant", "content": response.content})
                messages.append({"role": "user", "content": tool_results})

        # Build RecommendationResult
        total_saving = sum(r.estimated_monthly_saving_usd for r in final_recommendations)
        summary = (
            f"Found {len(final_recommendations)} recommendations. "
            f"Total potential saving: ${total_saving:.2f}/month."
        )

        result = RecommendationResult(
            recommendations=final_recommendations,
            total_potential_saving_usd=round(total_saving, 2),
            summary=summary,
        )

        self._print_summary(result)
        return result

    def _print_summary(self, result: RecommendationResult) -> None:
        if not result.recommendations:
            console.print("[yellow]No recommendations generated.[/yellow]")
            return

        table = Table(title="Recommendations", show_header=True)
        table.add_column("Priority", style="bold")
        table.add_column("Resource ID", style="cyan")
        table.add_column("Type")
        table.add_column("Action")
        table.add_column("Saving/mo", justify="right", style="green")

        priority_style = {"high": "red", "medium": "yellow", "low": "dim"}

        for rec in sorted(result.recommendations, key=lambda r: {"high": 0, "medium": 1, "low": 2}[r.priority]):
            style = priority_style.get(rec.priority, "")
            table.add_row(
                f"[{style}]{rec.priority.upper()}[/{style}]",
                rec.resource_id,
                rec.resource_type.upper(),
                rec.action,
                f"${rec.estimated_monthly_saving_usd:.2f}",
            )

        console.print(table)
        console.print(f"\n[green]✓ {len(result.recommendations)} recommendations retained as experience facts in shared memory[/green]")
        console.print(f"[bold green]Total potential saving: ${result.total_potential_saving_usd:.2f}/month[/bold green]\n")
