#!/usr/bin/env python3
"""Read-only: list AWS DevOps Agent Spaces in this account, across Regions.

Prints each Agent Space's name, ID and Region, plus the export commands for
guide step 1.2 (AGENT_SPACE_ID and AGENT_SPACE_REGION).

Usage:
  python3 scripts/list_agent_spaces.py                 # all supported commercial Regions
  python3 scripts/list_agent_spaces.py --region ap-south-1 --region us-east-1
  python3 scripts/list_agent_spaces.py --include-govcloud
"""
import argparse
from concurrent.futures import ThreadPoolExecutor

import boto3
from botocore.config import Config
from botocore.exceptions import BotoCoreError, ClientError

# Regions where AWS DevOps Agent is available:
# https://docs.aws.amazon.com/devopsagent/latest/userguide/about-aws-devops-agent-supported-regions.html
COMMERCIAL_REGIONS = [
    "us-east-1", "us-east-2", "us-west-2", "ca-central-1", "sa-east-1",
    "ap-south-1", "ap-southeast-1", "ap-southeast-2", "ap-northeast-1", "ap-northeast-2",
    "eu-central-1", "eu-west-1", "eu-west-2", "eu-west-3", "eu-north-1",
]
GOVCLOUD_REGIONS = ["us-gov-west-1"]


def spaces_in(region):
    """Return (region, [agent spaces], error message or None)."""
    client = boto3.client("devops-agent", region_name=region,
                          config=Config(connect_timeout=5, read_timeout=10, retries={"max_attempts": 2}))
    found, token = [], None
    try:
        while True:
            page = client.list_agent_spaces(**({"nextToken": token} if token else {}))
            found += page.get("agentSpaces", [])
            token = page.get("nextToken")
            if not token:
                return region, found, None
    except ClientError as err:
        return region, [], err.response.get("Error", {}).get("Code", "ClientError")
    except BotoCoreError as err:
        return region, [], type(err).__name__


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--region", action="append", help="Region to check (repeatable). Default: all supported Regions.")
    parser.add_argument("--include-govcloud", action="store_true", help="Also check AWS GovCloud (US-West)")
    args = parser.parse_args()

    regions = args.region or COMMERCIAL_REGIONS + (GOVCLOUD_REGIONS if args.include_govcloud else [])
    print(f"Checking {len(regions)} Region(s) for DevOps Agent Spaces...")
    with ThreadPoolExecutor(max_workers=8) as pool:
        results = list(pool.map(spaces_in, regions))

    rows = sorted(((region, s) for region, spaces, _ in results for s in spaces),
                  key=lambda r: (r[1].get("name", "").lower(), r[0]))
    errors = [(region, err) for region, _, err in results if err]

    if rows:
        print(f"\n{'NAME':30} {'AGENT SPACE ID':38} REGION")
        for region, s in rows:
            print(f"{s.get('name', '')[:30]:30} {s['agentSpaceId']:38} {region}")
    else:
        print("\nNo Agent Spaces found. Create one first (see Prerequisites), or check you're in the right account:")
        print("  aws sts get-caller-identity")

    if errors:
        print("\nCouldn't check: " + ", ".join(f"{r} ({e})" for r, e in errors))
        print("These are usually Regions that aren't enabled for this account, or where your role has no access.")

    if len(rows) == 1:
        region, s = rows[0]
        print("\nRun these to set the values for step 1.2:")
        print(f"  export AGENT_SPACE_ID={s['agentSpaceId']}")
        print(f"  export AGENT_SPACE_REGION={region}")
    elif rows:
        print("\nPick your Agent Space and run the matching pair of commands:")
        for region, s in rows:
            print(f"  # {s.get('name', '')}")
            print(f"  export AGENT_SPACE_ID={s['agentSpaceId']} AGENT_SPACE_REGION={region}")


if __name__ == "__main__":
    main()
