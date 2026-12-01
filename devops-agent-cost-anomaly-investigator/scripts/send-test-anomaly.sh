#!/bin/bash
# Sends a synthetic "Anomaly Detected" event to the forwarder Lambda.
# This posts a real webhook to the DevOps Agent and starts the custom agent.
#
# Usage: ./scripts/send-test-anomaly.sh [service-name] [impact-usd]
#   service-name  Cost Explorer service name (default: Amazon Elastic Compute Cloud - Compute)
#   impact-usd    Anomaly impact in USD (default: 1.5 x the stack's trigger threshold)
# Environment: STACK_NAME (default devops-agent-cost-anomaly)
#              STACK_REGION (default us-east-1). AWS_REGION is deliberately ignored:
#              CloudShell sets it to the session Region, but this stack always lives in us-east-1.
set -euo pipefail

SERVICE="${1:-Amazon Elastic Compute Cloud - Compute}"
STACK_NAME="${STACK_NAME:-devops-agent-cost-anomaly}"
REGION="${STACK_REGION:-us-east-1}"

if ! aws cloudformation describe-stacks --stack-name "${STACK_NAME}" --region "${REGION}" > /dev/null 2>&1; then
    echo "ERROR: stack '${STACK_NAME}' not found in ${REGION}." >&2
    echo "       Check the stack name (set STACK_NAME=<name> if you used another one)." >&2
    exit 1
fi
output() {
    aws cloudformation describe-stacks --stack-name "${STACK_NAME}" --region "${REGION}" \
        --query "Stacks[0].Outputs[?OutputKey=='$1'].OutputValue" --output text
}
FUNCTION=$(output ForwarderFunction)
THRESHOLD=$(output ImpactThresholdUSD)
if [[ -z "${FUNCTION}" || "${FUNCTION}" == "None" || -z "${THRESHOLD}" || "${THRESHOLD}" == "None" ]]; then
    echo "ERROR: stack ${STACK_NAME} (${REGION}) is missing outputs. Deploy the current template first." >&2
    exit 1
fi
IMPACT="${2:-$(python3 -c "print(round(${THRESHOLD} * 1.5, 2))")}"
if python3 -c "import sys; sys.exit(0 if ${IMPACT} >= ${THRESHOLD} else 1)"; then :; else
    echo "Note: impact \$${IMPACT} is below the trigger threshold \$${THRESHOLD}; the forwarder will skip it."
fi
ACCOUNT=$(aws sts get-caller-identity --query Account --output text)

# Most recent complete day (yesterday, UTC). BSD date (macOS) first, then GNU date (Linux/CloudShell).
END=$(date -u -v-1d +%Y-%m-%d 2>/dev/null || date -u -d yesterday +%Y-%m-%d)

EVENT=$(python3 - "$SERVICE" "$IMPACT" "$ACCOUNT" "$END" <<'EOF'
import json, sys, uuid
service, impact, account, end = sys.argv[1], float(sys.argv[2]), sys.argv[3], sys.argv[4]
print(json.dumps({
    "version": "0", "id": str(uuid.uuid4()), "source": "aws.ce",
    "detail-type": "Anomaly Detected", "account": account, "region": "us-east-1",
    "detail": {
        "anomalyId": f"test-{uuid.uuid4()}",
        "anomalyStartDate": f"{end}T00:00:00Z", "anomalyEndDate": f"{end}T00:00:00Z",
        "dimensionValue": service,
        "impact": {"totalImpact": impact, "maxImpact": impact,
                   "totalActualSpend": None, "totalExpectedSpend": None,
                   "totalImpactPercentage": None},
        "rootCauses": [], "accountId": account,
        "monitorName": "TEST - synthetic anomaly (send-test-anomaly.sh)",
        "anomalyDetailsLink": "https://console.aws.amazon.com/cost-management/home#/anomaly-detection"
    }
}))
EOF
)

echo "Trigger threshold: \$${THRESHOLD}"
echo "Sending synthetic anomaly: ${SERVICE} +\$${IMPACT} on ${END}"
OUT=$(mktemp)
aws lambda invoke --function-name "${FUNCTION}" --region "${REGION}" \
    --cli-binary-format raw-in-base64-out --payload "${EVENT}" "${OUT}" > /dev/null
cat "${OUT}"; echo
rm -f "${OUT}"
