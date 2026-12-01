# AWS DevOps Agent solutions

Ready-to-deploy solutions that extend [AWS DevOps Agent](https://docs.aws.amazon.com/devopsagent/latest/userguide/) with custom agents for AWS cost management. Each solution is self-contained in its own folder, with its own setup guide.

| Solution | What it does | How it runs | Start here |
|---|---|---|---|
| **[AWS DevOps Agent Cost Optimization Custom Agents](aws-devops-agent-cost-optimization-custom-agents/)** | 187 read-only, service-specific custom agents that find waste, idle resources and over-provisioning, and rank savings opportunities | On a schedule, or on demand | [README](aws-devops-agent-cost-optimization-custom-agents/README.md) |
| **[Cost anomaly investigator](devops-agent-cost-anomaly-investigator/)** | Autonomously investigates any AWS service whose daily spend rises above expected by a dollar threshold you choose. It checks the 7-day baseline and finds the resources and changes that caused the increase. | Event-driven, from AWS Cost Anomaly Detection | [README](devops-agent-cost-anomaly-investigator/README.md) |

## Which one do I need?

- **To reduce your ongoing AWS bill**, for example idle EC2 instances, unattached EBS volumes or oversized RDS: use **Cost Optimization Custom Agents**. They review each service regularly and recommend savings.
- **To find out why costs suddenly went up**, for example after a deployment, scaling event or configuration change: use the **Cost anomaly investigator**. It runs when an anomaly is detected and explains its cause.

The two solutions are independent. You can use either or both in the same Agent Space. Their custom agent names don't overlap.

## Common prerequisites

- An AWS account with an [AWS DevOps Agent Space](https://docs.aws.amazon.com/devopsagent/latest/userguide/getting-started-with-aws-devops-agent-creating-an-agent-space.html), with that account associated.
- Permission to deploy CloudFormation stacks, or to create custom agents in the DevOps Agent web app.
- AWS CloudShell, or a local terminal with the AWS CLI v2 and Python 3.

Each solution's README lists its exact permissions and steps.

## Get the code

```bash
git clone https://github.com/satishshedge/AWSDevOpsAgent.git
cd AWSDevOpsAgent
```

## Repository layout

```
AWSDevOpsAgent/
├── README.md                                          # this file
├── aws-devops-agent-cost-optimization-custom-agents/
│   ├── README.md                                      # overview and deployment options
│   ├── custom-agent-cloudformation-stacks/            # 187 CloudFormation stacks + deploy.sh
│   └── custom-agent-prompts/                          # 187 system prompts for web app import
└── devops-agent-cost-anomaly-investigator/
    ├── README.md                                      # step-by-step setup guide
    ├── agent/                                         # custom agent system prompt
    ├── cloudformation/                                # event pipeline (us-east-1)
    └── scripts/                                       # setup, test and cleanup scripts
```

## Safety

- All custom agents are instructed to be **read-only**. They recommend changes and never create, modify or delete resources.
- Never commit webhook secrets or credentials. The anomaly investigator stores its webhook secret in AWS Secrets Manager, and `.gitignore` blocks downloaded `.csv` credential files.
