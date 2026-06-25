"""
Cost_Extraction_Lambda - BebasBocor
Extracts AWS cost data from Cost Explorer and sends custom metrics to Datadog.
Triggered by EventBridge Rule every hour.
"""

import json
import os
import time
import logging
from datetime import datetime, timedelta, timezone

import boto3
import requests

# ── Logging setup ─────────────────────────────────────────────
logger = logging.getLogger("CostExtraction")
logger.setLevel(logging.INFO)


# ── Configuration ─────────────────────────────────────────────
DD_API_KEY = os.environ.get("DD_API_KEY")
DD_SITE = os.environ.get("DD_SITE", "datadoghq.com")
DD_METRIC_NAMESPACE = "aws.cost.bebasbocor"
AWS_ACCOUNT_ID = os.environ.get("AWS_ACCOUNT_ID", "unknown")
AWS_REGION = os.environ.get("AWS_REGION", "us-east-1")

COST_EXPLORER_TIMEOUT = 30  # seconds
DD_API_TIMEOUT = 30  # seconds
MAX_RETRIES = 3
INITIAL_BACKOFF = 1  # seconds


def get_cost_data(ce_client):
    """
    Fetch cost data from AWS Cost Explorer for the last 24 hours,
    grouped by SERVICE dimension with DAILY granularity.
    Uses exponential backoff on failure (1s, 2s, 4s).
    """
    end_date = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    start_date = (datetime.now(timezone.utc) - timedelta(days=1)).strftime("%Y-%m-%d")

    for attempt in range(MAX_RETRIES):
        try:
            response = ce_client.get_cost_and_usage(
                TimePeriod={"Start": start_date, "End": end_date},
                Granularity="DAILY",
                Metrics=["UnblendedCost"],
                GroupBy=[{"Type": "DIMENSION", "Key": "SERVICE"}],
            )
            logger.info(
                "Cost Explorer data fetched successfully for period %s to %s",
                start_date,
                end_date,
            )
            return response
        except Exception as e:
            backoff = INITIAL_BACKOFF * (2**attempt)
            logger.warning(
                "Cost Explorer API error (attempt %d/%d): %s. Retrying in %ds...",
                attempt + 1,
                MAX_RETRIES,
                str(e),
                backoff,
            )
            if attempt < MAX_RETRIES - 1:
                time.sleep(backoff)
            else:
                logger.error(
                    "Cost Explorer API failed after %d retries. Last error: %s",
                    MAX_RETRIES,
                    str(e),
                )
                raise

    return None


def format_metrics(cost_response):
    """
    Format Cost Explorer response into Datadog custom metrics.
    Each service becomes a separate gauge metric with appropriate tags.
    """
    metrics = []
    current_time = int(time.time())

    results_by_time = cost_response.get("ResultsByTime", [])
    for period in results_by_time:
        groups = period.get("Groups", [])
        for group in groups:
            service_name = group["Keys"][0]
            amount = float(group["Metrics"]["UnblendedCost"]["Amount"])

            metric = {
                "metric": DD_METRIC_NAMESPACE,
                "type": "gauge",
                "points": [[current_time, amount]],
                "tags": [
                    f"service_name:{service_name}",
                    f"account_id:{AWS_ACCOUNT_ID}",
                    f"region:{AWS_REGION}",
                ],
            }
            metrics.append(metric)

    logger.info("Formatted %d metrics from cost data", len(metrics))
    return metrics


def send_metrics_to_datadog(metrics):
    """
    Send formatted metrics to Datadog API with exponential backoff retry.
    Does NOT send partial metrics on failure.
    """
    url = f"https://api.{DD_SITE}/api/v1/series"
    headers = {
        "Content-Type": "application/json",
        "DD-API-KEY": DD_API_KEY,
    }
    payload = {"series": metrics}

    for attempt in range(MAX_RETRIES):
        try:
            response = requests.post(
                url,
                json=payload,
                headers=headers,
                timeout=DD_API_TIMEOUT,
            )
            response.raise_for_status()
            logger.info(
                "Successfully sent %d metrics to Datadog", len(metrics)
            )
            return True
        except Exception as e:
            backoff = INITIAL_BACKOFF * (2**attempt)
            logger.warning(
                "Datadog API error (attempt %d/%d): %s. Retrying in %ds...",
                attempt + 1,
                MAX_RETRIES,
                str(e),
                backoff,
            )
            if attempt < MAX_RETRIES - 1:
                time.sleep(backoff)
            else:
                logger.error(
                    "Datadog API failed after %d retries. "
                    "Metrics not sent: %d. Last attempt: %s",
                    MAX_RETRIES,
                    len(metrics),
                    datetime.now(timezone.utc).isoformat(),
                )
                raise

    return False


def handler(event, context):
    """
    Lambda handler - triggered by EventBridge every hour.
    Extracts cost data and sends to Datadog as custom metrics.
    """
    start_time = time.time()
    logger.info("Cost extraction started at %s", datetime.now(timezone.utc).isoformat())

    try:
        # Initialize Cost Explorer client
        ce_client = boto3.client("ce", region_name=AWS_REGION)

        # Step 1: Fetch cost data
        cost_response = get_cost_data(ce_client)

        # Step 2: Format metrics
        metrics = format_metrics(cost_response)

        if not metrics:
            logger.info("No cost data to send. Exiting.")
            return {"statusCode": 200, "body": "No cost data available"}

        # Step 3: Send to Datadog
        send_metrics_to_datadog(metrics)

        end_time = time.time()
        duration = end_time - start_time
        logger.info(
            "Cost extraction completed successfully. "
            "Start: %s, Duration: %.2fs, Records: %d",
            datetime.fromtimestamp(start_time, tz=timezone.utc).isoformat(),
            duration,
            len(metrics),
        )

        return {
            "statusCode": 200,
            "body": json.dumps(
                {
                    "message": "Cost metrics sent successfully",
                    "metrics_count": len(metrics),
                    "duration_seconds": round(duration, 2),
                }
            ),
        }

    except Exception as e:
        logger.error("Cost extraction failed: %s", str(e))
        return {
            "statusCode": 500,
            "body": json.dumps({"error": str(e)}),
        }
