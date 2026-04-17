"""
Dual Agent Memory — Main Runner

Runs both agents end-to-end against the shared Hindsight memory bank:

  1. SharedMemoryBank.initialize()  — create bank, seed mental models
  2. AWSResourceFinder.run()        — scan AWS, retain world facts
  3. AWSRecommender.run()           — reflect on memory, generate recommendations

Usage:
  python main.py

Set DEMO_MODE=true in .env to run without real AWS credentials.
"""

from __future__ import annotations

import sys
import time
from dotenv import load_dotenv
from rich.console import Console
from rich.rule import Rule

load_dotenv()

from agents.recommender import AWSRecommender
from agents.resource_finder import AWSResourceFinder
from memory.hindsight_client import SharedMemoryBank

console = Console()


def main() -> None:
    console.print(Rule("[bold]Dual Agent Memory[/bold]"))
    console.print("[dim]AWS Resource Finder  +  AWS Recommender  +  Hindsight Shared Memory[/dim]\n")

    # Step 1 — initialise the shared memory bank
    memory = SharedMemoryBank()
    memory.initialize()

    # Step 2 — Agent 1: scan and retain
    console.print(Rule("[cyan]Step 1 — AWS Resource Finder[/cyan]"))
    finder = AWSResourceFinder(memory=memory)
    scan_result = finder.run()

    if not scan_result.resources:
        console.print("[red]No resources found. Exiting.[/red]")
        sys.exit(1)

    # Brief pause — let Hindsight consolidate observations before Agent 2 reads
    console.print("[dim]Waiting for Hindsight observation consolidation...[/dim]")
    time.sleep(3)

    # Step 3 — Agent 2: reflect and recommend
    console.print(Rule("[magenta]Step 2 — AWS Recommender[/magenta]"))
    recommender = AWSRecommender(memory=memory)
    recommendation_result = recommender.run()

    # Final summary
    console.print(Rule("[bold green]Complete[/bold green]"))
    console.print(f"  Resources scanned:       {len(scan_result.resources)}")
    console.print(f"  Total monthly cost:       ${scan_result.total_monthly_cost_usd:.2f}")
    console.print(f"  Recommendations:          {len(recommendation_result.recommendations)}")
    console.print(f"  Potential monthly saving: ${recommendation_result.total_potential_saving_usd:.2f}")
    console.print(f"\n  Memory bank:              [link=http://localhost:9999]http://localhost:9999[/link] (Hindsight Control Plane)\n")


if __name__ == "__main__":
    main()
