# BebasBocor — Real-time AWS Cost Anomaly Detection & Auto-Remediation

Sistem deteksi anomali biaya infrastruktur AWS secara real-time dengan alur kerja remediasi otomatis. Menggunakan AWS Cost Explorer untuk data biaya, Datadog untuk deteksi anomali ML-based, dan Lambda untuk remediasi otomatis.

---

## Architecture

```
┌─────────────────┐    ┌───────────────────────┐    ┌─────────────────────┐
│  EventBridge    │───▶│ Cost_Extraction_Lambda │───▶│   Datadog API       │
│  (hourly cron)  │    │                       │    │  (Custom Metrics)   │
└─────────────────┘    └───────────────────────┘    └─────────┬───────────┘
                                                              │
                                                              ▼
┌─────────────────┐    ┌───────────────────────┐    ┌─────────────────────┐
│  Auto Scaling   │◀───│ Remediation_Lambda    │◀───│  Datadog Anomaly    │
│  / SNS Alert    │    │                       │    │  Monitor (webhook)  │
└─────────────────┘    └───────────────────────┘    └─────────────────────┘
```

### Flow

1. **EventBridge** triggers `Cost_Extraction_Lambda` every hour
2. Lambda fetches cost data from **AWS Cost Explorer** (last 24h, per service)
3. Cost data sent to **Datadog** as custom metrics (`aws.cost.bebasbocor`)
4. **Datadog Anomaly Monitor** detects deviations using ML (agile algorithm, 2-4 week baseline)
5. On anomaly, Datadog sends webhook to **Remediation_Lambda** via API Gateway
6. Remediation executes based on severity:
   - `high` → Scale down non-essential ASGs
   - `critical` → Request admin approval via SNS, escalate after 15min timeout

---

## Project Structure

```
bebasbocor/
├── README.md                          # This file
├── lambdas/
│   ├── cost_extraction/
│   │   ├── handler.py                 # Cost extraction logic
│   │   └── requirements.txt
│   └── remediation/
│       ├── handler.py                 # Webhook + remediation logic
│       └── requirements.txt
├── infrastructure/
│   └── template.yaml                  # AWS SAM template (IaC)
└── datadog/
    └── monitor.tf                     # Terraform: monitors, webhook, dashboard
```

---

## Deployment

### Prerequisites

- AWS CLI configured with appropriate credentials
- AWS SAM CLI installed
- Terraform installed
- Datadog account with API key and App key

### Step 1: Deploy AWS Infrastructure (SAM)

```bash
cd bebasbocor/infrastructure

sam build
sam deploy --guided \
  --parameter-overrides \
    DatadogApiKey=<YOUR_DD_API_KEY> \
    DatadogWebhookSecret=<YOUR_WEBHOOK_SECRET> \
    NonEssentialASGs=asg-1,asg-2 \
    AnomalyThresholdPercent=30
```

Note the `WebhookEndpointUrl` from the output.

### Step 2: Deploy Datadog Monitor (Terraform)

```bash
cd bebasbocor/datadog

terraform init
terraform apply \
  -var="datadog_api_key=<YOUR_DD_API_KEY>" \
  -var="datadog_app_key=<YOUR_DD_APP_KEY>" \
  -var="webhook_endpoint_url=<WEBHOOK_URL_FROM_STEP_1>"
```

### Step 3: Tag Your Auto Scaling Groups

For remediation to work, target ASGs must be tagged:

```bash
aws autoscaling create-or-update-tags --tags \
  ResourceId=<ASG_NAME> \
  ResourceType=auto-scaling-group \
  Key=BebasBocor:Remediable \
  Value=true \
  PropagateAtLaunch=true
```

---

## Security

- **Least Privilege IAM**: Each Lambda has minimal permissions scoped to specific resources
- **Webhook Verification**: HMAC-SHA256 signature validation on all incoming webhooks
- **Conditional Access**: Remediation Lambda can only modify ASGs tagged `BebasBocor:Remediable=true`
- **No Wildcards**: IAM policies avoid `*` on Resource (except CloudWatch Logs)
- **Secrets Management**: API keys passed as encrypted environment variables via SAM parameters

---

## Remediation Runbook

| Severity | Action | Auto? | Timeout |
|----------|--------|-------|---------|
| low | Log only | ✓ | — |
| medium | Log only | ✓ | — |
| high | Scale down non-essential ASGs to minimum | ✓ | 60s |
| critical | Request admin approval → escalate if no response | Partial | 15min |

---

## Monitoring

- **Datadog Dashboard**: `BebasBocor - AWS Cost Anomaly Detection`
- **CloudWatch Logs**: `/aws/lambda/CostExtraction` and `/aws/lambda/Remediation`
- **SNS Notifications**: Alert and escalation topics for critical events
