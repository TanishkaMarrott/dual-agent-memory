"""
Deterministic AWS scanning tools used by the AWS Resource Finder agent.

Each tool returns structured data — no LLM reasoning here.
The agent decides what to do with the results.

In DEMO_MODE=true these tools return mock data so the repo
runs without real AWS credentials.
"""

from __future__ import annotations

import json
import os
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

import boto3
from botocore.exceptions import ClientError

from models.schemas import AWSResource, ResourceState, ResourceType

DEMO_MODE = os.getenv("DEMO_MODE", "true").lower() == "true"
REGION = os.getenv("AWS_DEFAULT_REGION", "us-east-1")
MOCK_DATA_PATH = Path(__file__).parent.parent / "demo" / "mock_aws_data.json"


def _load_mock_data() -> dict:
    with open(MOCK_DATA_PATH) as f:
        return json.load(f)


# ---------------------------------------------------------------------------
# EC2
# ---------------------------------------------------------------------------

def scan_ec2_instances() -> list[AWSResource]:
    """List all EC2 instances with state and estimated cost."""
    if DEMO_MODE:
        mock = _load_mock_data()
        return [AWSResource(**r) for r in mock.get("ec2", [])]

    ec2 = boto3.client("ec2", region_name=REGION)
    resources = []

    try:
        paginator = ec2.get_paginator("describe_instances")
        for page in paginator.paginate():
            for reservation in page["Reservations"]:
                for inst in reservation["Instances"]:
                    state = inst["State"]["Name"]
                    instance_type = inst.get("InstanceType", "unknown")
                    # Rough cost estimate — t3.micro ~$0.01/hr = $7.30/month
                    cost_map = {"t3.micro": 7.30, "t3.small": 15.0, "t3.medium": 30.0,
                                "m5.large": 70.0, "m5.xlarge": 140.0}
                    monthly_cost = cost_map.get(instance_type, 50.0) if state == "running" else 0.0

                    tags = {t["Key"]: t["Value"] for t in inst.get("Tags", [])}
                    launch_time = inst.get("LaunchTime")

                    resources.append(AWSResource(
                        resource_id=inst["InstanceId"],
                        resource_type=ResourceType.EC2,
                        region=REGION,
                        state=ResourceState.RUNNING if state == "running" else ResourceState.STOPPED,
                        monthly_cost_usd=monthly_cost,
                        last_used=launch_time,
                        tags=tags,
                        metadata={"instance_type": instance_type},
                    ))
    except ClientError as e:
        print(f"[EC2 scan error] {e}")

    return resources


# ---------------------------------------------------------------------------
# S3
# ---------------------------------------------------------------------------

def scan_s3_buckets() -> list[AWSResource]:
    """List S3 buckets with size estimate and last-modified date."""
    if DEMO_MODE:
        mock = _load_mock_data()
        return [AWSResource(**r) for r in mock.get("s3", [])]

    s3 = boto3.client("s3", region_name=REGION)
    cw = boto3.client("cloudwatch", region_name=REGION)
    resources = []

    try:
        buckets = s3.list_buckets().get("Buckets", [])
        for bucket in buckets:
            name = bucket["Name"]
            creation_date = bucket.get("CreationDate")

            # Get bucket size from CloudWatch
            try:
                cw_response = cw.get_metric_statistics(
                    Namespace="AWS/S3",
                    MetricName="BucketSizeBytes",
                    Dimensions=[
                        {"Name": "BucketName", "Value": name},
                        {"Name": "StorageType", "Value": "StandardStorage"},
                    ],
                    StartTime=datetime.utcnow() - timedelta(days=2),
                    EndTime=datetime.utcnow(),
                    Period=86400,
                    Statistics=["Average"],
                )
                datapoints = cw_response.get("Datapoints", [])
                size_bytes = datapoints[-1]["Average"] if datapoints else 0
            except ClientError:
                size_bytes = 0

            size_gb = size_bytes / (1024 ** 3)
            monthly_cost = size_gb * 0.023  # S3 Standard: $0.023/GB/month

            resources.append(AWSResource(
                resource_id=name,
                resource_type=ResourceType.S3,
                region=REGION,
                state=ResourceState.AVAILABLE,
                monthly_cost_usd=monthly_cost,
                last_used=creation_date,
                metadata={"size_gb": round(size_gb, 2)},
            ))
    except ClientError as e:
        print(f"[S3 scan error] {e}")

    return resources


# ---------------------------------------------------------------------------
# RDS
# ---------------------------------------------------------------------------

def scan_rds_instances() -> list[AWSResource]:
    """List RDS instances with engine, class, and cost estimate."""
    if DEMO_MODE:
        mock = _load_mock_data()
        return [AWSResource(**r) for r in mock.get("rds", [])]

    rds = boto3.client("rds", region_name=REGION)
    resources = []

    try:
        paginator = rds.get_paginator("describe_db_instances")
        for page in paginator.paginate():
            for db in page["DBInstances"]:
                db_class = db.get("DBInstanceClass", "db.t3.micro")
                status = db.get("DBInstanceStatus", "available")
                cost_map = {"db.t3.micro": 15.0, "db.t3.small": 30.0,
                            "db.m5.large": 120.0, "db.r5.large": 180.0}
                monthly_cost = cost_map.get(db_class, 60.0)

                tags = {t["Key"]: t["Value"] for t in db.get("TagList", [])}

                resources.append(AWSResource(
                    resource_id=db["DBInstanceIdentifier"],
                    resource_type=ResourceType.RDS,
                    region=REGION,
                    state=ResourceState.RUNNING if status == "available" else ResourceState.STOPPED,
                    monthly_cost_usd=monthly_cost,
                    tags=tags,
                    metadata={"engine": db.get("Engine"), "class": db_class},
                ))
    except ClientError as e:
        print(f"[RDS scan error] {e}")

    return resources


# ---------------------------------------------------------------------------
# Lambda
# ---------------------------------------------------------------------------

def scan_lambda_functions() -> list[AWSResource]:
    """List Lambda functions with invocation recency and cost estimate."""
    if DEMO_MODE:
        mock = _load_mock_data()
        return [AWSResource(**r) for r in mock.get("lambda", [])]

    lambda_client = boto3.client("lambda", region_name=REGION)
    cw = boto3.client("cloudwatch", region_name=REGION)
    resources = []

    try:
        paginator = lambda_client.get_paginator("list_functions")
        for page in paginator.paginate():
            for fn in page["Functions"]:
                name = fn["FunctionName"]

                # Check invocations in last 30 days
                try:
                    cw_response = cw.get_metric_statistics(
                        Namespace="AWS/Lambda",
                        MetricName="Invocations",
                        Dimensions=[{"Name": "FunctionName", "Value": name}],
                        StartTime=datetime.utcnow() - timedelta(days=30),
                        EndTime=datetime.utcnow(),
                        Period=2592000,
                        Statistics=["Sum"],
                    )
                    invocations = sum(d["Sum"] for d in cw_response.get("Datapoints", []))
                except ClientError:
                    invocations = 0

                state = ResourceState.IDLE if invocations == 0 else ResourceState.RUNNING
                monthly_cost = 0.0 if invocations == 0 else max(0.20, invocations * 0.0000002)
                last_modified = fn.get("LastModified")

                resources.append(AWSResource(
                    resource_id=name,
                    resource_type=ResourceType.LAMBDA,
                    region=REGION,
                    state=state,
                    monthly_cost_usd=monthly_cost,
                    last_used=datetime.fromisoformat(last_modified.rstrip("Z")) if last_modified else None,
                    metadata={"runtime": fn.get("Runtime"), "invocations_30d": invocations},
                ))
    except ClientError as e:
        print(f"[Lambda scan error] {e}")

    return resources


# ---------------------------------------------------------------------------
# Tool registry — used by the Claude agent as tool definitions
# ---------------------------------------------------------------------------

TOOL_DEFINITIONS: list[dict[str, Any]] = [
    {
        "name": "scan_ec2_instances",
        "description": "Scan all EC2 instances in the AWS account. Returns instance IDs, states, types, and estimated monthly costs.",
        "input_schema": {"type": "object", "properties": {}, "required": []},
    },
    {
        "name": "scan_s3_buckets",
        "description": "Scan all S3 buckets. Returns bucket names, sizes in GB, and estimated monthly storage costs.",
        "input_schema": {"type": "object", "properties": {}, "required": []},
    },
    {
        "name": "scan_rds_instances",
        "description": "Scan all RDS database instances. Returns instance identifiers, engines, classes, and estimated costs.",
        "input_schema": {"type": "object", "properties": {}, "required": []},
    },
    {
        "name": "scan_lambda_functions",
        "description": "Scan all Lambda functions. Returns function names, invocation counts for the last 30 days, and idle status.",
        "input_schema": {"type": "object", "properties": {}, "required": []},
    },
]

TOOL_HANDLERS = {
    "scan_ec2_instances": scan_ec2_instances,
    "scan_s3_buckets": scan_s3_buckets,
    "scan_rds_instances": scan_rds_instances,
    "scan_lambda_functions": scan_lambda_functions,
}
