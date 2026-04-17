# Dual Agent Memory

Two Claude agents sharing a persistent Hindsight memory bank for AWS cost governance.

![Python](https://img.shields.io/badge/Python-3.12-blue)
![Claude Agent SDK](https://img.shields.io/badge/Claude-Agent%20SDK-orange)
![Hindsight](https://img.shields.io/badge/Memory-Hindsight-purple)
![AWS](https://img.shields.io/badge/Cloud-AWS-yellow)
![FastAPI](https://img.shields.io/badge/API-FastAPI-green)
![Docker](https://img.shields.io/badge/Infra-Docker-blue)

---

## What This Is

Most AI agent demos are stateless — each run starts from zero. This project shows a different pattern: **two specialised agents sharing persistent memory across sessions** using [Hindsight](https://hindsight.vectorize.io).

- **AWS Resource Finder** scans your AWS account and retains every resource as a world fact
- **AWS Recommender** reflects on shared memory to generate cost and cleanup recommendations
- Both agents read and write to **one shared Hindsight memory bank** — no direct coupling between them

---

## Architecture

```
┌─────────────────────────────────────────────────────────────────┐
│                     Hindsight Memory Bank                        │
│                     (aws-cloud-memory)                           │
│                                                                  │
│   Mental Models         Observations          World Facts        │
│   ─────────────         ────────────          ───────────        │
│   "Most expensive   ←── Auto-consolidated ←── EC2, S3, RDS,     │
│    resources"           from raw facts        Lambda facts       │
│   "Cleanup                                                       │
│    candidates"          Experience Facts                         │
│                         ────────────────                         │
│                         Recommendations                          │
│                         retained by Agent 2                      │
└────────────┬──────────────────────────────────┬─────────────────┘
             │ retain()                 reflect() │
             │ (world facts)          recall()    │
             │                    (experience facts)
    ┌────────┴────────┐                  ┌────────┴────────┐
    │  AWS Resource   │                  │  AWS            │
    │  Finder         │                  │  Recommender    │
    │  (Agent 1)      │                  │  (Agent 2)      │
    └────────┬────────┘                  └─────────────────┘
             │                           ↑ Reads ONLY from memory
             │ boto3                     ↑ Never calls AWS directly
    ┌────────┴────────┐
    │   AWS Account   │
    │  EC2 · S3       │
    │  RDS · Lambda   │
    └─────────────────┘
```

### Why Shared Memory Matters

Agent 2 (Recommender) **never calls AWS directly**. It only reads what Agent 1 retained. This means:

- Recommendations improve over time as more facts accumulate
- Mental models give consistent answers without re-scanning
- Memory persists across sessions — re-running the Recommender next week still has last week's facts
- The two agents are decoupled — swap either one without changing the other

---

## Tech Stack

| Layer | Technology |
|---|---|
| Agent framework | [Anthropic Claude API](https://docs.anthropic.com) (tool use loop) |
| Memory | [Hindsight](https://hindsight.vectorize.io) — retain / recall / reflect |
| AWS scanning | boto3 |
| Schemas | Pydantic v2 |
| Infra | Docker Compose |
| CLI output | Rich |

---

## Hindsight Memory Operations

| Operation | Used by | Purpose |
|---|---|---|
| `retain()` | Resource Finder | Store each AWS resource as a world fact |
| `retain()` | Recommender | Store each recommendation as an experience fact |
| `reflect()` | Recommender | Reason over all facts using mission + directives + mental models |
| `recall()` | Recommender | Targeted search for specific resource types or IDs |

### Mental Models (Pre-seeded)

Mental models are pre-computed answers to common queries. They update automatically when new facts arrive.

| Mental Model | Source Query |
|---|---|
| `expensive-resources` | "Which AWS resources are costing the most money?" |
| `cleanup-candidates` | "Which resources look unused, idle, or forgotten?" |
| `spend-patterns` | "What patterns exist in resource creation and abandonment?" |

---

## Quick Start

### 1. Start Hindsight

```bash
cp .env.example .env
# Fill in HINDSIGHT_API_LLM_API_KEY (Groq free tier works)
# Fill in ANTHROPIC_API_KEY

docker compose up -d
```

Hindsight API: http://localhost:8888  
Hindsight Control Plane (UI): http://localhost:9999

### 2. Install dependencies

```bash
pip install -r requirements.txt
```

### 3. Run (demo mode — no AWS credentials needed)

```bash
DEMO_MODE=true python main.py
```

### 4. Run against real AWS

```bash
# Add AWS credentials to .env
DEMO_MODE=false python main.py
```

---

## Demo Output

```
───────────────── Dual Agent Memory ─────────────────
AWS Resource Finder  +  AWS Recommender  +  Hindsight

[Memory] Bank 'aws-cloud-memory' ready at http://localhost:8888

──────────────── Step 1 — AWS Resource Finder ────────────────
╭─────────────────────────────────────────────╮
│ AWS Resource Finder starting scan...        │
╰─────────────────────────────────────────────╯
  → Calling tool: scan_ec2_instances
  ✓ Found 3 ec2 resources, retained in memory
  → Calling tool: scan_s3_buckets
  ✓ Found 3 s3 resources, retained in memory
  → Calling tool: scan_rds_instances
  ✓ Found 2 rds resources, retained in memory
  → Calling tool: scan_lambda_functions
  ✓ Found 3 lambda resources, retained in memory

        Resources Discovered
  ┌─────────┬───────┬──────────────────┐
  │ Service │ Count │ Est. Monthly Cost │
  ├─────────┼───────┼──────────────────┤
  │ EC2     │     3 │           $210.00 │
  │ S3      │     3 │            $24.61 │
  │ RDS     │     2 │           $180.00 │
  │ LAMBDA  │     3 │             $3.20 │
  │ TOTAL   │    11 │           $417.81 │
  └─────────┴───────┴──────────────────┘

✓ All 11 resources retained in shared Hindsight memory bank

──────────────── Step 2 — AWS Recommender ────────────────
╭──────────────────────────────────────────────╮
│ AWS Recommender reading shared memory...     │
╰──────────────────────────────────────────────╯
  → reflect_on_memory: "Which resources are most expensive?"
  ✓ Memory responded
  → reflect_on_memory: "Which resources appear unused or idle?"
  ✓ Memory responded

                   Recommendations
  ┌────────┬──────────────────────────────┬────────┬──────────────────┬─────────┐
  │Priority│ Resource ID                  │ Type   │ Action           │Saving/mo│
  ├────────┼──────────────────────────────┼────────┼──────────────────┼─────────┤
  │  HIGH  │ i-0abc123def456003           │ EC2    │ Downsize instance│ $70.00  │
  │  HIGH  │ old-backup-archive-2023      │ S3     │ Delete bucket    │  $5.75  │
  │ MEDIUM │ weekly-report-generator      │ LAMBDA │ Delete function  │  $0.00  │
  │ MEDIUM │ slack-notifier-v1            │ LAMBDA │ Delete function  │  $0.00  │
  │  LOW   │ temp-data-uploads            │ S3     │ Delete bucket    │  $0.46  │
  └────────┴──────────────────────────────┴────────┴──────────────────┴─────────┘

✓ 5 recommendations retained as experience facts in shared memory
Total potential saving: $76.21/month
```

---

## Project Structure

```
dual-agent-memory/
├── agents/
│   ├── resource_finder.py    # Agent 1 — scans AWS, retains world facts
│   └── recommender.py        # Agent 2 — reflects on memory, recommends
├── memory/
│   └── hindsight_client.py   # Shared bank — retain / recall / reflect
├── tools/
│   └── aws_tools.py          # EC2, S3, RDS, Lambda scanners
├── models/
│   └── schemas.py            # Pydantic schemas
├── demo/
│   └── mock_aws_data.json    # Mock data for DEMO_MODE
├── main.py                   # End-to-end runner
├── docker-compose.yml        # Hindsight service
└── .env.example
```

---

## Author

Built by [Tanishka Marrott](https://github.com/TanishkaMarrott) — AI Agent Systems Engineer
