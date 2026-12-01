#!/usr/bin/env python3
"""Read-only: show what this guide needs from a DevOps Agent Space.

Prints the AWS account role, the generic webhooks, the cost-anomaly-investigator
custom agent, and its triggers. Also checks that the role can call Cost Explorer
and CloudTrail.

Usage:
  python3 scripts/show_agent_space.py --agent-space-id <id> [--region ap-south-1]
"""
import argparse
import json

import boto3

AGENT_NAME = "cost-anomaly-investigator"
REQUIRED_ACTIONS = [
    "ce:GetCostAndUsage", "ce:GetAnomalies", "ce:GetSavingsPlansCoverage",
    "ce:GetReservationCoverage", "cloudtrail:LookupEvents",
]


def paginate(call, key, **kwargs):
    token = None
    while True:
        page = call(**kwargs, **({"nextToken": token} if token else {}))
        yield from page.get(key, [])
        token = page.get("nextToken")
        if not token:
            return


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--agent-space-id", required=True)
    parser.add_argument("--region", default="ap-south-1")
    args = parser.parse_args()
    space = args.agent_space_id
    client = boto3.client("devops-agent", region_name=args.region)

    print(f"Agent Space: {client.get_agent_space(agentSpaceId=space)['agentSpace']['name']} ({space})")

    role_arn = None
    for assoc in client.list_associations(agentSpaceId=space)["associations"]:
        if assoc["serviceId"] == "aws":
            role_arn = assoc["configuration"]["aws"]["assumableRoleArn"]
            print(f"AWS account role: {role_arn}")
        if assoc["serviceId"] == "event_channel":
            hooks = client.list_webhooks(agentSpaceId=space, associationId=assoc["associationId"])["webhooks"]
            for hook in hooks:
                print(f"Webhook: type={hook['webhookType']} url={hook['webhookUrl']}")
            if not any(h["webhookType"] == "hmac" for h in hooks):
                print("Webhook: no HMAC webhook found. Create one (guide step 1.3).")

    if role_arn:
        iam = boto3.client("iam")
        result = iam.simulate_principal_policy(PolicySourceArn=role_arn, ActionNames=REQUIRED_ACTIONS)
        for r in result["EvaluationResults"]:
            print(f"Role permission {r['EvalActionName']}: {r['EvalDecision']}")

    agent_id = None
    for asset in paginate(client.list_assets, "items", agentSpaceId=space, assetType="custom_agent"):
        if asset.get("metadata", {}).get("name") == AGENT_NAME:
            agent_id = asset["assetId"]
            print(f"Custom agent: {AGENT_NAME} {agent_id} tools={asset['metadata'].get('tools')}")
    if not agent_id:
        print(f"Custom agent: {AGENT_NAME} not found (guide step 4).")
        return

    found = False
    for trig in paginate(client.list_triggers, "items", agentSpaceId=space):
        if agent_id in json.dumps(trig.get("action", {})):
            found = True
            print(f"Trigger: {trig['triggerId']} type={trig['type']} status={trig['status']}")
    if not found:
        print("Trigger: none for this agent (guide step 5).")


if __name__ == "__main__":
    main()
