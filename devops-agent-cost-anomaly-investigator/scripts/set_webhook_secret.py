#!/usr/bin/env python3
"""Store the DevOps Agent HMAC webhook secret in Secrets Manager.

The secret is read without echo (or from stdin when piped), sent straight to
Secrets Manager over the AWS API, and never printed, logged, or passed as a
command-line argument.

Usage:
  python3 scripts/set_webhook_secret.py                       # prompts twice
  pbpaste | python3 scripts/set_webhook_secret.py             # from clipboard (macOS)
  python3 scripts/set_webhook_secret.py --stack-name <name> --region us-east-1
"""
import argparse
import base64
import binascii
import getpass
import sys

import boto3


def secret_arn(stack_name, region):
    stack = boto3.client("cloudformation", region_name=region).describe_stacks(StackName=stack_name)["Stacks"][0]
    for out in stack.get("Outputs", []):
        if out["OutputKey"] == "WebhookSecretArn":
            return out["OutputValue"]
    sys.exit(f"Stack {stack_name} has no WebhookSecretArn output. Deploy the current template first.")


def read_secret():
    if sys.stdin.isatty():
        first = getpass.getpass("DevOps Agent HMAC webhook secret (input hidden): ")
        if getpass.getpass("Enter it again to confirm: ") != first:
            sys.exit("The two entries don't match. Nothing was changed.")
        return first.strip()
    return sys.stdin.readline().strip()


def looks_like_hmac_secret(value):
    """DevOps Agent HMAC secrets are base64 of 32 bytes: 44 characters ending in '='."""
    try:
        return len(value) == 44 and len(base64.b64decode(value, validate=True)) == 32
    except (binascii.Error, ValueError):
        return False


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--stack-name", default="devops-agent-cost-anomaly")
    parser.add_argument("--region", default="us-east-1")
    parser.add_argument("--force", action="store_true",
                        help="store the value even if it doesn't look like a DevOps Agent HMAC secret")
    args = parser.parse_args()

    arn = secret_arn(args.stack_name, args.region)
    value = read_secret()
    if not value or any(c.isspace() for c in value):
        sys.exit("The secret is empty or contains whitespace. Nothing was changed.")
    if not looks_like_hmac_secret(value) and not args.force:
        sys.exit(
            f"The value is {len(value)} characters, but a DevOps Agent HMAC secret is 44 characters "
            "of base64 ending in '='. It was probably cut off while copying (check the last "
            "characters, including '='). Nothing was changed. Copy the full secret from the "
            "downloaded .csv and try again, or rotate the webhook to get a new one. "
            "Use --force to store it anyway.")

    resp = boto3.client("secretsmanager", region_name=args.region).put_secret_value(
        SecretId=arn, SecretString=value)
    print(f"Stored new version {resp['VersionId']} of {resp['Name']} ({len(value)} characters).")
    print("The forwarder picks it up automatically on its next webhook 401 or cold start.")


if __name__ == "__main__":
    main()
