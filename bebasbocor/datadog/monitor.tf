# ── Datadog Anomaly Monitor for BebasBocor ────────────────────
# Detects cost anomalies using Datadog's agile algorithm with
# 2-4 week historical baseline.

terraform {
  required_providers {
    datadog = {
      source  = "DataDog/datadog"
      version = "~> 3.0"
    }
  }
}

provider "datadog" {
  api_key = var.datadog_api_key
  app_key = var.datadog_app_key
}

# ── Variables ─────────────────────────────────────────────────
variable "datadog_api_key" {
  description = "Datadog API key"
  type        = string
  sensitive   = true
}

variable "datadog_app_key" {
  description = "Datadog Application key"
  type        = string
  sensitive   = true
}

variable "webhook_endpoint_url" {
  description = "BebasBocor webhook endpoint URL (from SAM deployment output)"
  type        = string
}

variable "notification_channel" {
  description = "Secondary alerting channel (e.g. @slack-channel or @pagerduty)"
  type        = string
  default     = "@slack-bebasbocor-alerts"
}

# ── Anomaly Monitor ──────────────────────────────────────────
resource "datadog_monitor" "cost_anomaly" {
  name    = "BebasBocor - AWS Cost Anomaly Detection"
  type    = "query alert"
  message = <<-EOT
    ## AWS Cost Anomaly Detected

    **Service:** {{service_name.name}}
    **Current Value:** {{value}}
    **Expected Baseline:** {{threshold}}
    **Deviation:** Above expected baseline

    Automatic remediation has been triggered via webhook.

    {{#is_alert}}
    @webhook-bebasbocor-remediation
    {{/is_alert}}

    {{#is_no_data}}
    No cost data received - check Cost Extraction Lambda.
    ${var.notification_channel}
    {{/is_no_data}}
  EOT

  query = "avg(last_5m):anomalies(avg:aws.cost.bebasbocor{*} by {service_name}, 'agile', 2, direction='above', interval=300, alert_window='last_10m', count_default_zero='true', seasonality='weekly') >= 1"

  monitor_thresholds {
    critical          = 1
    critical_recovery = 0
  }

  notify_no_data    = true
  no_data_timeframe = 120
  renotify_interval = 60
  timeout_h         = 0

  tags = [
    "team:bebasbocor",
    "project:cost-anomaly",
    "env:production",
  ]
}

# ── Webhook Integration ──────────────────────────────────────
resource "datadog_webhook" "bebasbocor_remediation" {
  name = "bebasbocor-remediation"
  url  = var.webhook_endpoint_url

  custom_headers = jsonencode({
    "Content-Type"   = "application/json"
    "X-DD-Signature" = "{{$signature}}"
  })

  payload = jsonencode({
    service_name = "${{service_name.name}}"
    severity     = "${{alert_priority}}"
    alert_id     = "${{id}}"
    alert_title  = "${{title}}"
    timestamp    = "${{last_triggered_at}}"
    metric_value = "${{value}}"
    threshold    = "${{threshold}}"
    tags         = "${{tags}}"
  })

  encode_as = "json"
}

# ── Dashboard for Cost Monitoring ─────────────────────────────
resource "datadog_dashboard" "bebasbocor" {
  title       = "BebasBocor - AWS Cost Anomaly Detection"
  layout_type = "ordered"
  description = "Real-time AWS cost monitoring with anomaly detection"

  widget {
    timeseries_definition {
      title = "AWS Cost by Service (with Anomaly Bands)"
      request {
        q            = "anomalies(avg:aws.cost.bebasbocor{*} by {service_name}, 'agile', 2)"
        display_type = "line"
      }
    }
  }

  widget {
    timeseries_definition {
      title = "Total AWS Cost (24h Rolling)"
      request {
        q            = "sum:aws.cost.bebasbocor{*}"
        display_type = "area"
      }
    }
  }

  widget {
    toplist_definition {
      title = "Top 10 Costliest Services"
      request {
        q = "top(avg:aws.cost.bebasbocor{*} by {service_name}, 10, 'mean', 'desc')"
      }
    }
  }

  widget {
    query_value_definition {
      title     = "Total Daily Cost"
      autoscale = true
      request {
        q          = "sum:aws.cost.bebasbocor{*}"
        aggregator = "sum"
      }
    }
  }

  widget {
    event_stream_definition {
      title      = "Remediation Events"
      query      = "tags:project:cost-anomaly"
      event_size = "s"
    }
  }
}

# ── Outputs ───────────────────────────────────────────────────
output "monitor_id" {
  description = "ID of the Datadog anomaly monitor"
  value       = datadog_monitor.cost_anomaly.id
}

output "dashboard_url" {
  description = "URL of the BebasBocor dashboard"
  value       = datadog_dashboard.bebasbocor.url
}
