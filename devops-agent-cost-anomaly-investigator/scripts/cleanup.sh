#!/bin/bash
# Removes the anomaly pipeline stack. The custom agent and its event trigger are
# removed separately (see README, "Cleanup").
set -euo pipefail
STACK_NAME="${1:-devops-agent-cost-anomaly}"
# Ignores AWS_REGION (CloudShell sets it to the session Region); the stack is always in us-east-1.
REGION="${STACK_REGION:-us-east-1}"

echo "Deleting ${STACK_NAME} in ${REGION} (anomaly subscription, SNS topic, rule, Lambda, secret)..."
aws cloudformation delete-stack --stack-name "${STACK_NAME}" --region "${REGION}"
aws cloudformation wait stack-delete-complete --stack-name "${STACK_NAME}" --region "${REGION}"
echo "Done. Secrets Manager keeps the secret for 7-30 days before permanent deletion."
