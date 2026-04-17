"""
AWS Resource Finder — Agent 1

Responsibility:
  - Scan the AWS account for EC2, S3, RDS, and Lambda resources
  - Retain each discovered resource as a world fact in the shared Hindsight bank
  - Return a structured ScanResult for downstream use by the Recommender

How it works:
  1. Claude receives a system prompt with scanning instructions
  2. Claude decides which scan tools to call (and in what order)
  3. Each tool result is parsed into AWSResource objects
  4. Every resource is retained into the shared Hindsight memory bank
  5. The agent produces a final ScanResult summary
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
from models.schemas import AWSResource, ScanResult
from tools.aws_tools import TOOL_DEFINITIONS, TOOL_HANDLERS

console = Console()

SYSTEM_PROMPT = """You are the AWS Resource Finder — a cloud scanning agent.

Your job is to discover all AWS resources in the account and report what you find.

Instructions:
1. Call each scan tool exactly once: scan_ec2_instances, scan_s3_buckets, scan_rds_instances, scan_lambda_functions
2. After all scans complete, produce a concise summary including:
   - Total number of resources found per service
   - Total estimated monthly cost
   - Any resources that appear stopped, idle, or potentially unused
3. Be factual — do not make recommendations, only report findings.
"""


class AWSResourceFinder:
    def __init__(self, memory: SharedMemoryBank) -> None:
        self.memory = memory
        self.client = anthropic.Anthropic(api_key=os.getenv("ANTHROPIC_API_KEY"))
        self.model = "claude-opus-4-6"

    def run(self) -> ScanResult:
        console.print(Panel("[bold cyan]AWS Resource Finder[/bold cyan] starting scan...", expand=False))

        messages = [{"role": "user", "content": "Scan the AWS account and report all resources found."}]
        all_resources: list[AWSResource] = []

        # Agentic loop — Claude calls tools until it has a final answer
        while True:
            response = self.client.messages.create(
                model=self.model,
                max_tokens=4096,
                system=SYSTEM_PROMPT,
                tools=TOOL_DEFINITIONS,
                messages=messages,
            )

            # Collect any text Claude produced
            for block in response.content:
                if hasattr(block, "text") and block.text:
                    console.print(f"[dim]{block.text}[/dim]")

            # Done — no more tool calls
            if response.stop_reason == "end_turn":
                break

            # Process tool calls
            if response.stop_reason == "tool_use":
                tool_results = []

                for block in response.content:
                    if block.type != "tool_use":
                        continue

                    tool_name = block.name
                    console.print(f"  [yellow]→ Calling tool:[/yellow] {tool_name}")

                    handler = TOOL_HANDLERS.get(tool_name)
                    if not handler:
                        result_content = json.dumps({"error": f"Unknown tool: {tool_name}"})
                    else:
                        resources: list[AWSResource] = handler()
                        all_resources.extend(resources)

                        # Retain each resource as a world fact in Hindsight
                        for resource in resources:
                            fact = resource.to_fact()
                            self.memory.retain(
                                content=fact,
                                context=f"aws-scan-{datetime.utcnow().strftime('%Y-%m-%d')}",
                            )

                        result_content = json.dumps(
                            [r.model_dump(mode="json") for r in resources],
                            default=str,
                        )
                        console.print(f"  [green]✓[/green] Found {len(resources)} {tool_name.split('_')[1]} resources, retained in memory")

                    tool_results.append({
                        "type": "tool_result",
                        "tool_use_id": block.id,
                        "content": result_content,
                    })

                # Append assistant turn + tool results and continue loop
                messages.append({"role": "assistant", "content": response.content})
                messages.append({"role": "user", "content": tool_results})

        # Build ScanResult
        total_cost = sum(r.monthly_cost_usd for r in all_resources)
        regions = list({r.region for r in all_resources})

        scan_result = ScanResult(
            resources=all_resources,
            total_monthly_cost_usd=round(total_cost, 2),
            regions_scanned=regions,
        )

        self._print_summary(scan_result)
        return scan_result

    def _print_summary(self, result: ScanResult) -> None:
        table = Table(title="Resources Discovered", show_header=True)
        table.add_column("Service", style="cyan")
        table.add_column("Count", justify="right")
        table.add_column("Est. Monthly Cost", justify="right", style="yellow")

        from collections import Counter
        counts = Counter(r.resource_type for r in result.resources)
        costs = {}
        for r in result.resources:
            costs[r.resource_type] = costs.get(r.resource_type, 0) + r.monthly_cost_usd

        for rtype, count in counts.items():
            table.add_row(rtype.upper(), str(count), f"${costs[rtype]:.2f}")

        table.add_row("[bold]TOTAL[/bold]", str(len(result.resources)), f"[bold]${result.total_monthly_cost_usd:.2f}[/bold]")
        console.print(table)
        console.print(f"\n[green]✓ All {len(result.resources)} resources retained in shared Hindsight memory bank[/green]\n")
