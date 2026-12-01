#!/usr/bin/env python3
"""Create or update the cost-anomaly-investigator custom agent in a DevOps Agent Space.

Usage:
  python3 scripts/deploy_custom_agent.py --agent-space-id <id> [--region ap-south-1]

Requires a boto3 version with the 'devops-agent' client (pip install -U boto3).
"""
import argparse
import pathlib
import sys

import boto3

NAME = "cost-anomaly-investigator"
TOOLS = ["use_aws", "lookup_cloudtrail_events", "query_cloudwatch_logs"]
PROMPT_FILE = pathlib.Path(__file__).resolve().parent.parent / "agent" / f"{NAME}.md"


def find_agent(client, space_id):
    token = None
    while True:
        kwargs = {"agentSpaceId": space_id}
        if token:
            kwargs["nextToken"] = token
        page = client.list_assets(**kwargs)
        for asset in page.get("items", []):
            if asset.get("assetType") == "custom_agent" and asset.get("metadata", {}).get("name") == NAME:
                return asset["assetId"]
        token = page.get("nextToken")
        if not token:
            return None


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--agent-space-id", required=True)
    parser.add_argument("--region", default="ap-south-1")
    args = parser.parse_args()

    client = boto3.client("devops-agent", region_name=args.region)
    prompt = PROMPT_FILE.read_text(encoding="utf-8")
    metadata = {"name": NAME, "tools": TOOLS, "skills": [], "memory_stores": []}
    path = f"{NAME}.md"

    asset_id = find_agent(client, args.agent_space_id)
    if asset_id is None:
        resp = client.create_asset(
            agentSpaceId=args.agent_space_id,
            assetType="custom_agent",
            metadata=metadata,
            content={"file": {"path": path, "body": {"text": prompt}}},
        )
        asset_id = resp["asset"]["assetId"]
        print(f"Created custom agent {NAME}: {asset_id}")
    else:
        client.update_asset(agentSpaceId=args.agent_space_id, assetId=asset_id, metadata=metadata)
        client.update_asset_file(
            agentSpaceId=args.agent_space_id, assetId=asset_id, path=path,
            content={"text": prompt},
        )
        print(f"Updated custom agent {NAME}: {asset_id}")

    print(f"Trigger action reference: custom:{asset_id}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
