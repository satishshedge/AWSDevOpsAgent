# Autonomous cost anomaly investigation with AWS DevOps Agent

This guide sets up autonomous cost investigations. When an AWS service's daily spend rises above expected by **at least a dollar amount you choose** (the *trigger threshold*), an AWS DevOps Agent custom agent, `cost-anomaly-investigator`, investigates without anyone asking. It:

- checks the anomaly day's cost against the trailing 7-day daily average;
- breaks the increase down by usage type, Region and account, and tells usage growth apart from a rate change (for example, Savings Plan or Reserved Instance coverage dropping);
- finds the resources involved, and the change behind the increase (CloudTrail, CloudWatch);
- writes a report (artifact) in the DevOps Agent web app, with recommendations.

Setup takes about 20 minutes. Everything except one step can be done from **AWS CloudShell** in the browser, with nothing to install locally.

> **Choose your trigger threshold before you start.** It's one value, set once when you deploy the stack (Step 2). It controls:
> - when Cost Anomaly Detection alerts;
> - which events reach the agent;
> - the agent's 7-day check.
>
> Examples: `5` for testing or a small account, `25`–`100` for production accounts with larger daily spend. You can change it later by updating the stack.

---

## Contents

1. [How it works](#1-how-it-works)
2. [Where each step runs](#2-where-each-step-runs)
3. [Prerequisites](#3-prerequisites)
4. [Step 0: Get the files into AWS CloudShell](#step-0-get-the-files-into-aws-cloudshell)
5. [Step 1: Collect the values you need](#step-1-collect-the-values-you-need)
6. [Step 2: Deploy the event pipeline](#step-2-deploy-the-event-pipeline)
7. [Step 3: Store the webhook secret](#step-3-store-the-webhook-secret)
8. [Step 4: Create the custom agent](#step-4-create-the-custom-agent)
9. [Step 5: Add the event trigger](#step-5-add-the-event-trigger)
10. [Step 6: Test](#step-6-test)
11. [How the webhook secret is protected](#how-the-webhook-secret-is-protected)
12. [Operating it](#operating-it) (including [running the agent manually](#running-the-agent-manually))
13. [Troubleshooting](#troubleshooting)
14. [Limitations](#limitations)
15. [Cleanup](#cleanup)
16. [Files in this folder](#files-in-this-folder)

---

## 1. How it works

```
AWS Cost Anomaly Detection                                         (us-east-1)
  ├─ monitor: AWS services (one model per service), runs ~3x a day
  └─ subscription: IMMEDIATE, impact >= threshold ──► SNS topic (required for IMMEDIATE alerts)
        │
        ▼
Amazon EventBridge event: source "aws.ce", detail-type "Anomaly Detected"
        │  rule: this monitor, impact >= threshold
        ▼
Lambda forwarder ── reads the HMAC secret from Secrets Manager, signs the request,
        │            adds the threshold to the payload
        │  HTTPS POST
        ▼
AWS DevOps Agent generic HMAC webhook                              (Agent Space Region)
        ├──► Event trigger, filter: data.metadata.source == 'aws-cost-anomaly-detection'
        │        ▼
        │    Custom agent cost-anomaly-investigator
        │        └─ 7-day rule (vs threshold), cost drivers, commitments, resources, CloudTrail ──► artifact
        └──► Standard incident investigation (created for every webhook event)
```

### Who does what

| Component | Role |
|---|---|
| **AWS Cost Anomaly Detection** | Watches cost for each AWS service and decides when something is an anomaly. The agent doesn't monitor cost itself. |
| **Anomaly subscription** | Alerts immediately when impact (actual − expected spend) is at least the threshold. Only IMMEDIATE alerts are published to EventBridge. |
| **EventBridge rule + Lambda** | Signs the anomaly, adds the threshold, and sends it to the DevOps Agent webhook. |
| **Custom agent event trigger** | Starts the custom agent when a cost anomaly arrives on the webhook. Other webhook events are ignored. |
| **Custom agent** | Checks the 7-day rule against the threshold and finds the cause. It's read-only. |

### How the threshold and the 7-day rule work together

With a threshold of **T** dollars:

1. Cost Anomaly Detection measures **impact = actual spend − expected spend**. Expected spend comes from a machine-learning model that accounts for weekly patterns and growth, so it isn't a plain 7-day average. The pipeline fires when impact ≥ T.
2. The custom agent then applies the plain rule: **anomaly-day cost − average daily cost of the previous 7 days > T**. Its report shows the daily costs, the average, the difference, T, and whether the rule was met.

The Lambda sends T to the agent with every event, so the stack parameter is the only place the threshold is set.

---

## 2. Where each step runs

| Step | Where | Why there |
|---|---|---|
| 0. Get the files | **AWS CloudShell** (us-east-1): `git clone`, or upload a zip | Browser-based shell that already has the AWS CLI, Python and your console credentials |
| 1. Collect values | DevOps Agent console and web app (IDs, webhook) + **CloudShell** (monitor ARN, checks) | |
| 2. Deploy the pipeline | **CloudShell** (CLI) **or** the **CloudFormation console** (upload the template, fill in a form) | Either works. The console shows the threshold as a form field. |
| 3. Store the webhook secret | **CloudShell** | Hidden prompt. The secret never appears on screen or in a command. |
| 4. Create the custom agent | **CloudShell** | Uses the DevOps Agent API through boto3 |
| 5. Add the event trigger | **DevOps Agent web app** | Event triggers can only be created there |
| 6. Test | **CloudShell** + DevOps Agent web app | |

Prefer your own machine? Every CloudShell step also works in a local terminal with the AWS CLI v2, Python 3.9+ and credentials for the target account. See [Running locally instead](#running-locally-instead).

---

## 3. Prerequisites

### Accounts and services

| Requirement | Notes |
|---|---|
| An AWS account where you can deploy CloudFormation with IAM resources | The pipeline is deployed in **us-east-1**, the home Region of Cost Anomaly Detection. |
| An **AWS DevOps Agent Space** with this AWS account associated | Any supported Region. Examples here use `ap-south-1`. See [Creating an Agent Space](https://docs.aws.amazon.com/devopsagent/latest/userguide/getting-started-with-aws-devops-agent-creating-an-agent-space.html). |
| At least 10 days of cost history | Cost Anomaly Detection needs it before it can flag a service. |

### Permissions for the person deploying

CloudShell uses the permissions of the identity you're signed in to the console with. That identity needs:

- **us-east-1:** CloudFormation; IAM (create role); Lambda; EventBridge; SNS; Secrets Manager (`secretsmanager:PutSecretValue` on the stack's secret); CloudWatch Logs; Cost Explorer (`ce:*AnomalySubscription*`, `ce:GetAnomalyMonitors`); CloudShell (`cloudshell:*`, or the `AWSCloudShellFullAccess` managed policy).
- **DevOps Agent:** `aidevops:ListAgentSpaces`, `aidevops:ListAssets`, `aidevops:CreateAsset`, `aidevops:UpdateAsset`, `aidevops:UpdateAssetFile`, `aidevops:GetAgentSpace`, `aidevops:ListAssociations`, `aidevops:ListWebhooks`, `aidevops:ListTriggers`.
- `iam:SimulatePrincipalPolicy`, used by the check script only.
- Access to the DevOps Agent web app.

### Permissions for the DevOps Agent's AWS role

The custom agent works through the role the Agent Space uses for your AWS account. That role needs:
- `ce:GetCostAndUsage`, `ce:GetAnomalies`, `ce:GetSavingsPlansCoverage`, `ce:GetReservationCoverage`
- `cloudtrail:LookupEvents`
- read access to the services it inspects (describe/list calls and CloudWatch metrics)

The AWS managed policy `AIDevOpsAgentAccessPolicy`, attached to the default auto-created role, includes all of these. Step 1.4 checks this.

---

## Step 0: Get the files into AWS CloudShell

### 0.1 Open CloudShell in us-east-1

1. Sign in to the AWS Management Console for the target account.
2. Switch the Region selector (top right) to **US East (N. Virginia) us-east-1**.
3. Choose the **CloudShell** icon (`>_`) in the top navigation bar, or open <https://console.aws.amazon.com/cloudshell/home?region=us-east-1>.

Files in your CloudShell home directory (`$HOME`, 1 GB per Region) are kept between sessions. They're deleted after 120 days without a session in that Region.

### 0.2 Get the files

**Option A, clone from GitHub (recommended):** Git is preinstalled in CloudShell.

```bash
cd ~ && git clone https://github.com/satishshedge/AWSDevOpsAgent.git
cd ~/AWSDevOpsAgent/devops-agent-cost-anomaly-investigator
chmod +x scripts/*.sh scripts/*.py
```

To get later updates, run `git -C ~/AWSDevOpsAgent pull`.

**Option B, upload a zip:** use this if CloudShell can't reach GitHub, or you have a modified local copy. CloudShell uploads one file at a time, so zip the folder first.

1. On your computer, from the directory that contains this folder:
   ```bash
   zip -r devops-agent-cost-anomaly-investigator.zip devops-agent-cost-anomaly-investigator -x '*.DS_Store' '*__pycache__*'
   ```
   On Windows, right-click the folder → **Send to** → **Compressed (zipped) folder**.
2. In CloudShell, choose **Actions** → **Upload file**, select `devops-agent-cost-anomaly-investigator.zip`, then choose **Upload**. It lands in `/home/cloudshell-user`.
3. Unzip it and move into the folder:
   ```bash
   cd ~ && unzip -o devops-agent-cost-anomaly-investigator.zip && cd devops-agent-cost-anomaly-investigator
   chmod +x scripts/*.sh scripts/*.py
   ```

### 0.3 Install an up-to-date boto3

The scripts use the `devops-agent` client, which needs a recent boto3. CloudShell's preinstalled version may be older.

```bash
pip3 install --user --upgrade boto3
python3 -c "import boto3; boto3.client('devops-agent', region_name='us-east-1'); print('boto3', boto3.__version__, 'OK')"
```

If you open a new CloudShell session later, `cd` back into the folder (`~/AWSDevOpsAgent/devops-agent-cost-anomaly-investigator` if you cloned it). The boto3 install is kept.

---

## Step 1: Collect the values you need

Run the commands in CloudShell, from the `devops-agent-cost-anomaly-investigator` folder. The variables last for the current session. If CloudShell times out, set them again.

### 1.1 Trigger threshold

```bash
export THRESHOLD_USD=5        # your trigger threshold in USD (1 or more), for example 5, 25 or 100
```

### 1.2 DevOps Agent Space ID and Region

List the Agent Spaces in this account. The script checks every Region where DevOps Agent is available, and it's read-only.

```bash
python3 scripts/list_agent_spaces.py
```

Example output:

```
Checking 15 Region(s) for DevOps Agent Spaces...

NAME                           AGENT SPACE ID                         REGION
my-agent-space                 1a2b3c4d-1111-2222-3333-444455556666   ap-south-1

Run these to set the values for step 1.2:
  export AGENT_SPACE_ID=1a2b3c4d-1111-2222-3333-444455556666
  export AGENT_SPACE_REGION=ap-south-1
```

Copy and run the two `export` lines it prints. If you have more than one Agent Space, it prints a pair of export commands for each one, so run the pair for the space you want.

- To check only some Regions: `--region ap-south-1 --region us-east-1`.
- For AWS GovCloud (US-West): add `--include-govcloud`.

You can also find the ID in the DevOps Agent console: open your Agent Space. The ID is the last part of its ARN, `arn:aws:aidevops:<region>:<account>:agentspace/<AGENT_SPACE_ID>`.

### 1.3 Cost Anomaly Detection monitor for AWS services

```bash
aws ce get-anomaly-monitors --region us-east-1 \
  --query "AnomalyMonitors[?MonitorDimension=='SERVICE'].[MonitorName,MonitorArn]" --output text
```

Most accounts already have `Default-Services-Monitor`. If nothing is returned, create one. A new monitor takes about 24 hours to start detecting anomalies.

```bash
aws ce create-anomaly-monitor --region us-east-1 \
  --anomaly-monitor '{"MonitorName":"Services-Monitor","MonitorType":"DIMENSIONAL","MonitorDimension":"SERVICE"}'
```

```bash
export MONITOR_ARN=<monitor-arn>
```

### 1.4 DevOps Agent generic HMAC webhook

Each Agent Space can have **one** HMAC webhook. If one already exists, for example for CloudWatch alarm integrations, reuse it. The event trigger filter in Step 5 keeps the two uses separate.

- **To create one:** DevOps Agent web app → **Capabilities** → **Webhooks** → **Add webhook** → **HMAC**. Choose **Download .csv file**, or copy the URL and the secret. The secret is shown only once.
- **If you don't have the secret:** open the webhook → **Actions** → **Edit** → **Rotate webhook**. This keeps the URL and creates a new secret. Every other sender using this webhook then needs the new secret.

You only need the **URL** now. You'll enter the secret in Step 3, at a hidden prompt.

```bash
export WEBHOOK_URL=https://event-ai.<region>.api.aws/webhook/generic/<id>
```

Don't paste the secret into commands, files, chat or tickets. See [How the webhook secret is protected](#how-the-webhook-secret-is-protected).

### 1.5 Check the Agent Space

```bash
python3 scripts/show_agent_space.py --agent-space-id "$AGENT_SPACE_ID" --region "$AGENT_SPACE_REGION"
```

Expected output, before Step 4:

```
Agent Space: <name> (<id>)
AWS account role: arn:aws:iam::<account>:role/service-role/DevOpsAgentRole-...
Webhook: type=hmac url=https://event-ai.<region>.api.aws/webhook/generic/<id>
Role permission ce:GetCostAndUsage: allowed
Role permission ce:GetAnomalies: allowed
Role permission ce:GetSavingsPlansCoverage: allowed
Role permission ce:GetReservationCoverage: allowed
Role permission cloudtrail:LookupEvents: allowed
Custom agent: cost-anomaly-investigator not found (guide step 4).
```

If any permission shows `implicitDeny`, attach `AIDevOpsAgentAccessPolicy` to that role, or add the missing actions.

---

## Step 2: Deploy the event pipeline

The template `cloudformation/cost-anomaly-to-devops-agent.yaml` creates these resources in us-east-1:

| Resource | Name (default prefix `cost-anomaly`) |
|---|---|
| SNS topic and policy allowing `costalerts.amazonaws.com` to publish (this account only) | `cost-anomaly-alerts` |
| Anomaly subscription: IMMEDIATE, `ANOMALY_TOTAL_IMPACT_ABSOLUTE >= <threshold>` | `cost-anomaly-immediate-<threshold>usd` |
| Secrets Manager secret, created with a random placeholder value | `cost-anomaly/devops-agent-webhook-secret` |
| Lambda forwarder (Python 3.12) and log group (14-day retention) | `cost-anomaly-forwarder` |
| IAM role for the Lambda: write to its own log group, read its one secret | `cost-anomaly-forwarder-role` |
| EventBridge rule: `aws.ce` / `Anomaly Detected`, this monitor, impact ≥ threshold, with retries | `cost-anomaly-to-devops-agent` |

Existing anomaly subscriptions, such as a daily email digest, are not changed.

### Parameters

| Parameter (console label) | Required | Description |
|---|---|---|
| `ImpactThresholdUSD` (**Trigger threshold (USD)**) | **Yes, no default** | Your threshold T. Must be 1 or more. CloudFormation refuses to deploy without it. |
| `AnomalyMonitorArn` (**Cost Anomaly Detection monitor ARN**) | Yes | Monitor from step 1.3 |
| `WebhookUrl` (**DevOps Agent HMAC webhook URL**) | Yes | URL from step 1.4 |
| `ResourcePrefix` (**Resource name prefix**) | No, default `cost-anomaly` | Prefix for all resource names |

The template has **no secret parameter**. The HMAC secret is stored separately in Step 3.

> **Already deployed once in this account?** Resource names come from `ResourcePrefix`, so two stacks with the same prefix collide (`AWS::EarlyValidation::ResourceExistenceCheck`).
> - **To change the threshold** of the existing pipeline, don't create a new stack. Update the existing one (see [Changing the threshold](#changing-the-threshold)).
> - **To run a second, independent pipeline**, for example with a different monitor, use a new stack name **and** a new `ResourcePrefix`. Pass the stack name to the scripts with `--stack-name` / `STACK_NAME`. Two pipelines on the same monitor both start the agent for anomalies above both thresholds.

### Option A: Deploy from CloudShell

```bash
aws cloudformation deploy \
  --template-file cloudformation/cost-anomaly-to-devops-agent.yaml \
  --stack-name devops-agent-cost-anomaly \
  --parameter-overrides \
    ImpactThresholdUSD="$THRESHOLD_USD" \
    AnomalyMonitorArn="$MONITOR_ARN" \
    WebhookUrl="$WEBHOOK_URL" \
  --capabilities CAPABILITY_NAMED_IAM \
  --region us-east-1
```

### Option B: Deploy from the CloudFormation console

1. Open the [CloudFormation console in us-east-1](https://console.aws.amazon.com/cloudformation/home?region=us-east-1) → **Create stack** → **With new resources (standard)**.
2. **Prepare template:** *Choose an existing template*. **Template source:** *Upload a template file* → **Choose file** → select `cloudformation/cost-anomaly-to-devops-agent.yaml` from the folder on your computer → **Next**.
3. **Stack name:** `devops-agent-cost-anomaly`. The scripts use this name by default. If you choose another, pass it to them with `--stack-name` / `STACK_NAME`.
4. Fill in the parameters. The **Trigger** group comes first:
   - **Trigger threshold (USD):** your value, for example `5`.
   - **Cost Anomaly Detection monitor ARN:** from step 1.3.
   - **DevOps Agent HMAC webhook URL:** from step 1.4.
   - Leave **Resource name prefix** as is unless you need different names.
5. **Next** → leave the stack options as they are → **Next**.
6. Tick **I acknowledge that AWS CloudFormation might create IAM resources with custom names** → **Submit**.
7. Wait for **CREATE_COMPLETE**, about 2 minutes.

### Check (CloudShell)

```bash
aws cloudformation describe-stacks --stack-name devops-agent-cost-anomaly --region us-east-1 \
  --query 'Stacks[0].[StackStatus,Outputs[].[OutputKey,OutputValue]]' --output text

aws ce get-anomaly-subscriptions --region us-east-1 \
  --query "AnomalySubscriptions[?starts_with(SubscriptionName,'cost-anomaly')].[SubscriptionName,Frequency,ThresholdExpression.Dimensions.Values[0],Subscribers[0].Status]" \
  --output text
```

The stack should be `CREATE_COMPLETE`, and its outputs should include `ImpactThresholdUSD` with your value. The subscription should show `IMMEDIATE`, your threshold, and `CONFIRMED`.

---

## Step 3: Store the webhook secret

In CloudShell:

```bash
python3 scripts/set_webhook_secret.py --stack-name devops-agent-cost-anomaly --region us-east-1
```

Paste the HMAC secret at the prompt, then again to confirm. Nothing is shown as you type. In CloudShell, paste with **Ctrl+Shift+V** (Windows/Linux) or **Cmd+V** (macOS). Expected output:

```
Stored new version <id> of cost-anomaly/devops-agent-webhook-secret (44 characters).
```

A DevOps Agent HMAC secret is **44 characters and ends with `=`**. If the paste loses characters, which often happens to the trailing `=` or at a line break, the script refuses the value and stores nothing. Copy the full value from the `.csv` and run it again. If you no longer have the full secret, rotate the webhook to get a new one.

Delete the downloaded `.csv` file once the secret is stored.

---

## Step 4: Create the custom agent

The custom agent's instructions are in `agent/cost-anomaly-investigator.md`. The script creates the agent, or updates it if one with that name already exists, with these tools: `use_aws`, `lookup_cloudtrail_events`, `query_cloudwatch_logs`. In CloudShell:

```bash
python3 scripts/deploy_custom_agent.py --agent-space-id "$AGENT_SPACE_ID" --region "$AGENT_SPACE_REGION"
```

Expected output:

```
Created custom agent cost-anomaly-investigator: ki-xxxxxxxx-xxxx-xxxx-xxxx-xxxxxxxxxxxx
Trigger action reference: custom:ki-xxxxxxxx-...
```

The threshold is not set here. The agent reads it from each event (`data.metadata.thresholdUSD`). Manual runs from the web app use $5 unless you give a threshold in the run prompt. See [Running the agent manually](#running-the-agent-manually).

What the agent does on each run:

1. Reads the anomaly and the threshold T from the webhook payload: service, account, dates, impact, root causes.
2. Pulls daily cost for the service for the anomaly day and the 7 days before it, then calculates the average and the difference, and compares it with T.
3. Breaks the increase down by usage type, Region and linked account, and compares cost with usage quantity to separate usage growth from a rate change.
4. For rate changes and commitment-eligible services, checks Savings Plans and Reserved Instance coverage, to find usage that moved to On-Demand pricing.
5. Finds the resources involved, using resource-level cost data if enabled, otherwise describe/list calls and CloudWatch metrics.
6. Looks up CloudTrail write events around the anomaly to find the change, who made it and when.
7. Writes an artifact titled `Cost anomaly: <service> <date>`. It contains:
   - a summary
   - the 7-day table, with T
   - cost drivers
   - resources
   - the root cause, with a confidence rating
   - recommendations
   - links

The agent is instructed to stay read-only and to keep Cost Explorer calls under 25 per run. To change its behaviour, edit `agent/cost-anomaly-investigator.md` and run the script again. In CloudShell, edit with `nano agent/cost-anomaly-investigator.md`, or upload a new version.

---

## Step 5: Add the event trigger

This step is done in the **DevOps Agent web app**, because event triggers can only be created there. The API supports schedule triggers only.

1. Open the DevOps Agent web app for your Agent Space.
2. Go to **Agents** → **Custom agents** → **cost-anomaly-investigator** → **Triggers** tab.
3. Choose **+** (create).
4. **Trigger type:** **Event**.
5. **Event source:** the generic webhook from step 1.4.
6. **Filter expression:**
   ```
   data.metadata.source == 'aws-cost-anomaly-detection'
   ```
   The Lambda sets this field on every anomaly it sends. The agent therefore runs only for cost anomalies and receives the full payload, including the threshold, as context. Other events on the same webhook, such as CloudWatch alarms, don't start it.
7. Choose **Create**.

**Check (CloudShell):**

```bash
python3 scripts/show_agent_space.py --agent-space-id "$AGENT_SPACE_ID" --region "$AGENT_SPACE_REGION"
```

The last line should be `Trigger: goal-... type=EVENT_BASED status=Active`.

---

## Step 6: Test

### 6.1 Synthetic anomaly (CloudShell)

Only Cost Anomaly Detection can publish `aws.ce` events. The test script therefore sends a made-up anomaly straight to the Lambda forwarder. It posts a real webhook, so it starts a real custom agent run and a standard investigation.

The script reads the threshold from the stack. By default it sends an anomaly 1.5 times the threshold, so the test always clears it.

```bash
./scripts/send-test-anomaly.sh "Amazon Elastic Compute Cloud - Compute"
# or with an explicit impact:
./scripts/send-test-anomaly.sh "Amazon Elastic Compute Cloud - Compute" 12.50
```

Expected output, with a threshold of 5:

```
Trigger threshold: $5
Sending synthetic anomaly: Amazon Elastic Compute Cloud - Compute +$7.5 on <yesterday>
{"incidentId": "cost-anomaly-test-...", "status": 200}
```

An impact below the threshold prints a note and returns `{"skipped": true}`. This shows the threshold being enforced.

Then, in the **DevOps Agent web app**:

| Where | What you should see | When |
|---|---|---|
| **Agents → cost-anomaly-investigator → History** | A run titled "Event trigger: eventChannel", which completes | Starts within ~10 s, takes 5–10 min |
| Same run → artifact | `Cost anomaly: Amazon Elastic Compute Cloud - Compute <date>` with real Cost Explorer numbers and your threshold | When the run completes |
| **Incident Response** | Investigation titled "Cost anomaly: … above expected" | Within ~10 s, takes a few minutes |

The test event has no real spend figures, so the agent will usually report that the 7-day rule was **not** met and that the alert looks synthetic. That's the expected result. It still lists the resources behind the service's normal cost.

To test another service, use its name exactly as Cost Explorer shows it, for example `"Amazon Relational Database Service"` or `"AWS Lambda"`.

### 6.2 Real anomaly

When Cost Anomaly Detection flags a service with impact ≥ threshold:

1. The Lambda log shows `Webhook response: 200` (see [Operating it](#operating-it)).
2. The custom agent run and the standard investigation appear in the DevOps Agent web app.

---

## How the webhook secret is protected

The HMAC secret lets anyone send events that your Agent Space will trust, so treat it like a password.

| Where | How |
|---|---|
| CloudFormation template and stack parameters | **Not present.** The stack creates the secret with a random placeholder. Stack updates don't overwrite the stored value. |
| Command line and shell history | **Not present.** `set_webhook_secret.py` reads it from a hidden prompt or stdin and sends it over the AWS API. It never prints it. |
| Secrets Manager | Stored encrypted at rest with the AWS managed key `aws/secretsmanager`. |
| Lambda | Read at runtime with `secretsmanager:GetSecretValue`, kept in memory only, never logged. It's not an environment variable. |
| Lambda IAM role | Can read only this one secret. |
| In transit | Only the HMAC signature is sent to the webhook, over HTTPS. The secret itself never leaves AWS. |

Good practice:

- Don't paste the secret into chat, tickets, wikis, code or `.env` files. If it was exposed, rotate it (below).
- Delete the downloaded `.csv` once the secret is stored.
- If other integrations use the same HMAC webhook, they need the secret too. Store it the same way (Secrets Manager, read at runtime), not in Lambda environment variables or template parameters.

---

## Operating it

### Where to look

| Question | Where |
|---|---|
| Did Cost Anomaly Detection flag anything? | Billing and Cost Management → **Cost Anomaly Detection** → Anomalies, or the command below |
| Did the event reach the DevOps Agent? | Lambda log group `/aws/lambda/cost-anomaly-forwarder` (CloudWatch console, or the command below) |
| What did the custom agent find? | DevOps Agent web app → Agents → cost-anomaly-investigator → History |

In CloudShell:

```bash
# Anomalies at or above your threshold in the last 7 days
aws ce get-anomalies --region us-east-1 \
  --date-interval StartDate=$(date -u -d '7 days ago' +%F 2>/dev/null || date -u -v-7d +%F),EndDate=$(date -u +%F) \
  --total-impact NumericOperator=GREATER_THAN_OR_EQUAL,StartValue="${THRESHOLD_USD:-5}" \
  --query 'Anomalies[].[AnomalyStartDate,DimensionValue,Impact.TotalImpact]' --output table

# Webhook deliveries in the last day
aws logs tail /aws/lambda/cost-anomaly-forwarder --region us-east-1 --since 1d \
  --filter-pattern '"Webhook response"'
```

### Running the agent manually

You can run the agent at any time from the DevOps Agent web app, without waiting for an anomaly. For example, you can use it to look into a cost increase you've already noticed.

> **Note:** A manual run has no anomaly event attached, so it doesn't know the threshold you set on the stack. **It uses $5 unless you give a threshold in the run prompt.** Always include your threshold, for example `threshold 50`, when you run it manually. Triggered runs get the threshold from the event, so they aren't affected.

To find the threshold your stack uses:

```bash
aws cloudformation describe-stacks --stack-name devops-agent-cost-anomaly --region us-east-1 \
  --query "Stacks[0].Outputs[?OutputKey=='ImpactThresholdUSD'].OutputValue" --output text
```

**From the agent page:**

1. Open **Agents** → **Custom agents** → **cost-anomaly-investigator**.
2. Choose the dropdown arrow next to **Run Now**, then choose **Run with prompt**.
3. Enter the threshold, for example:
   ```
   threshold 50
   ```
4. Choose **Run with prompt**. Follow the run on the **History** tab.

Don't use plain **Run Now**. It starts the run without a prompt, so the $5 default applies.

**From Chat:** ask, for example, `Run cost-anomaly-investigator with threshold 50`.

What a manual run does:

1. Asks Cost Anomaly Detection for anomalies from the last 3 days with impact at or above the threshold.
2. Investigates the **largest anomaly by dollar impact**.
3. Names the report after that anomaly's service, for example `Cost anomaly: Amazon Elastic Container Service <date>`.

It doesn't scan every service or resource. It only investigates anomalies that Cost Anomaly Detection has already flagged. If none meet the threshold, the report says so.

### Timing

| Stage | Typical delay |
|---|---|
| Spend happens → shows in Cost Explorer | Up to 24 h |
| Cost Explorer → anomaly detected | Detection runs ~3 times a day |
| Anomaly → custom agent starts | Seconds |
| Custom agent run | 5–10 min |

### Changing the threshold

Update the stack with the new value. Nothing else needs to change: the subscription, the rule and the Lambda are updated together, and the agent reads the new value from the next event. The stored secret is not affected.

- **CloudShell:**
  ```bash
  aws cloudformation deploy --template-file cloudformation/cost-anomaly-to-devops-agent.yaml \
    --stack-name devops-agent-cost-anomaly --capabilities CAPABILITY_NAMED_IAM --region us-east-1 \
    --parameter-overrides ImpactThresholdUSD=25
  ```
  Parameters you don't list keep their current values.
- **CloudFormation console:** select the stack → **Update** → *Use existing template* → change **Trigger threshold (USD)** → **Next** → tick the IAM acknowledgement → **Submit**.

The subscription is updated in place. Its name changes to match the threshold, for example `cost-anomaly-immediate-25usd`.

### Rotating the webhook secret

1. Rotate the webhook in the DevOps Agent web app. The URL stays the same.
2. Store the new secret in CloudShell:
   ```bash
   python3 scripts/set_webhook_secret.py --stack-name devops-agent-cost-anomaly
   ```
3. Nothing else is needed for this pipeline. When the webhook rejects the old signature, the Lambda re-reads the secret and retries once.
4. Update every other sender that uses the same webhook.

### Cost

| Item | Cost |
|---|---|
| Cost Anomaly Detection, SNS, EventBridge, Lambda, CloudShell | Effectively $0 at this volume |
| Secrets Manager secret | $0.40/month |
| Cost Explorer API calls by the custom agent (~10–25 per run, $0.01 each) | ~$0.10–0.25 per anomaly |
| Agent runs | Per AWS DevOps Agent pricing |

A lower threshold means more runs. With a per-service monitor, a $5 threshold triggers much more often than $100. Raise it if it gets noisy.

---

## Running locally instead

Every CloudShell step works in a local terminal. You need:

- AWS CLI v2 with credentials for the target account (`aws sts get-caller-identity` to check).
- Python 3.9+ and a recent boto3:
  ```bash
  python3 -m venv .venv && source .venv/bin/activate && pip install -U boto3
  ```
- Run the commands from the unzipped folder. On macOS you can feed the secret from the clipboard instead of the prompt: `pbpaste | python3 scripts/set_webhook_secret.py`.

---

## Troubleshooting

| Symptom | Likely cause | Fix |
|---|---|---|
| `Parameters: [ImpactThresholdUSD] must have values` | Threshold not provided | Pass `ImpactThresholdUSD=<value>` (CLI) or fill in **Trigger threshold (USD)** (console). |
| `ImpactThresholdUSD failed to satisfy constraint` | Threshold below 1 or not a number | Use a whole or decimal dollar amount of 1 or more. |
| `Failed to create the changeset ... AWS::EarlyValidation::ResourceExistenceCheck` | Another stack in this account already uses the same `ResourcePrefix`, so the SNS topic, role, Lambda, log group and rule names already exist. Or resources were left behind by an earlier deployment. | Update the existing stack instead (to change the threshold), or deploy with a different `ResourcePrefix`. Then delete the failed stack, which has no resources: `aws cloudformation delete-stack --stack-name <failed-stack> --region us-east-1`. |
| `send-test-anomaly.sh` / `cleanup.sh`: `Stack with id devops-agent-cost-anomaly does not exist` | Older copy of the scripts followed `AWS_REGION`, which CloudShell sets to the session Region (for example ap-south-1) | Use the current scripts. They always look in us-east-1 unless you set `STACK_REGION`. With an old copy, run `AWS_REGION=us-east-1 ./scripts/send-test-anomaly.sh`. |
| `ERROR: stack '<name>' not found in us-east-1` | Stack deployed under a different name | `STACK_NAME=<your-stack-name> ./scripts/send-test-anomaly.sh` |
| `UnknownServiceError: devops-agent` | boto3 too old | Step 0.3: `pip3 install --user --upgrade boto3` |
| `unzip: cannot find or open` in CloudShell (Option B) | Upload went to a different directory, or a different file name | Run `ls ~` and use the uploaded file's name |
| Variables like `$AGENT_SPACE_ID` are empty | New CloudShell session | Run the `export` commands from Step 1 again |
| Stack fails on `AnomalySubscription` | Monitor ARN is wrong | Check `MONITOR_ARN` (step 1.3), then redeploy. |
| Test returns `Webhook failed: 403` / Lambda log: `Webhook response: 403 - Invalid request` or `401`, then `ERROR: signature rejected` | The stored secret doesn't match the webhook: still the placeholder, cut off while pasting (not 44 characters), from before a rotation, or from an API key webhook | Run Step 3 again with the full current secret (44 characters, ends with `=`). If you're not sure you have it, rotate the webhook first. Use the **HMAC** webhook. |
| Lambda log: `below threshold ..., skipping` | Anomaly impact smaller than your threshold | Expected. Lower the threshold if you want these investigated. |
| Lambda log: `AccessDeniedException` on Secrets Manager | Secret was replaced outside CloudFormation | Redeploy the stack, then run Step 3. |
| `set_webhook_secret.py` or `send-test-anomaly.sh`: missing outputs | Stack deployed from an older template, or under another name | Redeploy with the current template. Pass `--stack-name` / `STACK_NAME=<name>`. |
| No anomalies at all | New monitor (<24 h), service has <10 days of history, threshold high for your spend, or spend genuinely normal | Wait. Check the console's Anomalies list. Consider a lower threshold. |
| Anomaly in console but Lambda not invoked | Impact < threshold, anomaly from a different monitor, or it was only in a DAILY/WEEKLY digest | Only IMMEDIATE subscriptions emit EventBridge events. Check the anomaly's impact and monitor. |
| Webhook 200 but no custom agent run | Event trigger missing, paused, on a different source, or the filter doesn't match | Run `scripts/show_agent_space.py`. Check the trigger is Active and the filter is exactly `data.metadata.source == 'aws-cost-anomaly-detection'`. The Agent Space's vended logs show a notice explaining why a trigger didn't run. |
| Manual run investigated an anomaly below your threshold, or not the one you expected | Run started without a threshold in the prompt, so the $5 default applied | Use **Run with prompt** and include your threshold, for example `threshold 50`. The agent investigates the largest anomaly by dollar impact. See [Running the agent manually](#running-the-agent-manually). |
| Custom agent run waits | A custom agent runs one invocation at a time | It runs when the current one finishes. Bursts of anomalies queue up. |
| Report says resource-level cost data is not enabled | Cost Explorer resource-level data is off | Optional: enable it in Cost Explorer preferences (paid) for per-resource cost. The agent falls back to metrics without it. |

---

## Limitations

- **Every webhook event also creates a standard DevOps Agent investigation.** The generic webhook does this for every event, and the trigger filter only controls the custom agent. Treat the investigation as a quick first look and the custom agent's artifact as the detailed cost analysis.
- **The trigger is model-based.** Cost Anomaly Detection's expected spend isn't a 7-day average. The report always shows the 7-day comparison against your threshold, but some anomalies won't meet it, and some 7-day increases may never be flagged.
- **Detection is delayed** by up to about a day after the spend.
- **One threshold for all services.** To use different thresholds for different services, deploy the stack again with another `ResourcePrefix` and a monitor scoped to those services.
- **One HMAC webhook per Agent Space.** It's shared with any other HMAC-based integration in that space.

---

## Cleanup

1. In CloudShell, delete the pipeline stack: anomaly subscription, SNS topic, rule, Lambda, role, secret and log group.
   ```bash
   ./scripts/cleanup.sh devops-agent-cost-anomaly
   ```
   Or, in the CloudFormation console: select the stack → **Delete**. Secrets Manager keeps the deleted secret for a recovery window (7–30 days).
2. DevOps Agent web app: **Agents** → **cost-anomaly-investigator** → **Triggers** → delete the event trigger, then delete the custom agent.
3. Leave the anomaly monitor in place if other alerts use it. It's free.
4. Optional: delete the files from CloudShell: `rm -rf ~/AWSDevOpsAgent` (cloned) or `rm -rf ~/devops-agent-cost-anomaly-investigator ~/devops-agent-cost-anomaly-investigator.zip` (uploaded).

---

## Files in this folder

| Path | Purpose |
|---|---|
| `cloudformation/cost-anomaly-to-devops-agent.yaml` | Event pipeline (us-east-1). The threshold is a required parameter. |
| `agent/cost-anomaly-investigator.md` | Custom agent instructions (system prompt). The threshold is read from each event. |
| `scripts/set_webhook_secret.py` | Store the HMAC secret in Secrets Manager from a hidden prompt or stdin |
| `scripts/deploy_custom_agent.py` | Create or update the custom agent |
| `scripts/list_agent_spaces.py` | Read-only: list Agent Spaces across Regions and print the step 1.2 export commands |
| `scripts/show_agent_space.py` | Read-only check of role permissions, webhook, custom agent and trigger |
| `scripts/send-test-anomaly.sh` | Send a synthetic anomaly (default 1.5 × threshold) to the forwarder. Starts real agent runs. |
| `scripts/cleanup.sh` | Delete the pipeline stack |
| `.gitignore` | Keeps downloaded webhook `.csv` files, `.env` files, virtual environments and zips out of Git |

## References

- [Custom agents (DevOps Agent)](https://docs.aws.amazon.com/devopsagent/latest/userguide/working-with-devops-agent-custom-agents-index.html) and [Executing custom agents](https://docs.aws.amazon.com/devopsagent/latest/userguide/custom-agents-executing-custom-agents.html)
- [Invoking DevOps Agent through webhook](https://docs.aws.amazon.com/devopsagent/latest/userguide/configuring-integrations-and-knowledge-invoking-devops-agent-through-webhook.html)
- [Using EventBridge with Cost Anomaly Detection](https://docs.aws.amazon.com/cost-management/latest/userguide/cad-eventbridge.html)
- [Detecting unusual spend with Cost Anomaly Detection](https://docs.aws.amazon.com/cost-management/latest/userguide/manage-ad.html)
- [Getting started with AWS CloudShell](https://docs.aws.amazon.com/cloudshell/latest/userguide/getting-started.html) and [Copying multiple files](https://docs.aws.amazon.com/cloudshell/latest/userguide/multiple-files-upload-download.html)
- [AWS Secrets Manager best practices](https://docs.aws.amazon.com/secretsmanager/latest/userguide/best-practices.html)
