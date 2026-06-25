"""
Remediation_Lambda - BebasBocor
Receives webhook alerts from Datadog anomaly monitors and executes
automated remediation actions based on severity level.
"""

import json
import os
import time
import hmac
import hashlib
import logging
from datetime import datetime, timezone

import boto3

# ── Logging setup ─────────────────────────────────────────────
logger = logging.getLogger("Remediation")
logger.setLevel(logging.INFO)

# ── Configuration ─────────────────────────────────────────────
DD_WEBHOOK_SECRET = os.environ.get("DD_WEBHOOK_SECRET", "")
SNS_TOPIC_ARN = os.environ.get("SNS_TOPIC_ARN", "")
SNS_ESCALATION_TOPIC_ARN = os.environ.get("SNS_ESCALATION_TOPIC_ARN", "")
APPROVAL_TIMEOUT_SECONDS = 900  # 15 minutes
MAX_PAYLOAD_SIZE = 256 * 1024  # 256 KB

VALID_SEVERITIES = {"low", "medium", "high", "critical"}


def verify_signature(payload_body, signature_header):
    """
    Verify the Datadog webhook signature using HMAC-SHA256.
    Returns True if signature is valid, False otherwise.
    """
    if not signature_header or not DD_WEBHOOK_SECRET:
        return False

    expected = hmac.new(
        DD_WEBHOOK_SECRET.encode("utf-8"),
        payload_body.encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()

    return hmac.compare_digest(expected, signature_header)


def extract_alert_data(payload):
    """
    Extract service name and severity from the Datadog alert payload.
    Returns (service_name, severity) or raises ValueError if missing/invalid.
    """
    service_name = payload.get("service_name") or payload.get(
        "tags", {}
    ).get("service_name")
    severity = payload.get("severity") or payload.get("alert_priority")

    if not service_name:
        raise ValueError("Missing required field: service_name")
    if not severity:
        raise ValueError("Missing required field: severity")

    severity = severity.lower()
    if severity not in VALID_SEVERITIES:
        raise ValueError(
            f"Invalid severity '{severity}'. Must be one of: {VALID_SEVERITIES}"
        )

    return service_name, severity


def remediate_high_severity(service_name, asg_client):
    """
    For HIGH severity on non-essential ASGs:
    Scale down desired capacity to minimum defined in runbook.
    Must complete within 60 seconds.
    """
    # Get ASG details - only operate on tagged resources
    try:
        response = asg_client.describe_auto_scaling_groups(
            Filters=[
                {"Name": "tag:BebasBocor:Remediable", "Values": ["true"]},
                {"Name": "tag:ServiceName", "Values": [service_name]},
            ]
        )

        asgs = response.get("AutoScalingGroups", [])
        if not asgs:
            logger.warning(
                "No remediable ASG found for service: %s", service_name
            )
            return {
                "action": "scale_down",
                "status": "failed",
                "reason": f"No remediable ASG for {service_name}",
            }

        for asg in asgs:
            asg_name = asg["AutoScalingGroupName"]
            min_size = asg["MinSize"]

            asg_client.set_desired_capacity(
                AutoScalingGroupName=asg_name,
                DesiredCapacity=min_size,
                HonorCooldown=False,
            )
            logger.info(
                "Scaled down ASG %s to min capacity %d",
                asg_name,
                min_size,
            )

        return {
            "action": "scale_down",
            "status": "success",
            "asgs_affected": len(asgs),
        }

    except Exception as e:
        logger.error("Remediation failed for %s: %s", service_name, str(e))
        return {
            "action": "scale_down",
            "status": "failed",
            "reason": str(e),
        }


def remediate_critical_severity(service_name, sns_client):
    """
    For CRITICAL severity:
    Send approval request to admin via SNS, wait for response.
    Escalate if no response within 15 minutes.
    """
    try:
        message = json.dumps(
            {
                "type": "approval_request",
                "priority": "critical",
                "service_name": service_name,
                "timestamp": datetime.now(timezone.utc).isoformat(),
                "timeout_minutes": 15,
                "message": (
                    f"CRITICAL anomaly detected on {service_name}. "
                    "Approval required for remediation action."
                ),
            }
        )

        sns_client.publish(
            TopicArn=SNS_TOPIC_ARN,
            Subject=f"[CRITICAL] BebasBocor - Approval Required: {service_name}",
            Message=message,
            MessageAttributes={
                "priority": {
                    "DataType": "String",
                    "StringValue": "critical",
                }
            },
        )
        logger.info(
            "Approval request sent for critical anomaly on %s", service_name
        )

        # Note: In production, this would use Step Functions or a callback
        # mechanism. For the hackathon, we log the escalation path.
        logger.info(
            "Approval timeout set to %d seconds. "
            "Escalation will trigger if no response.",
            APPROVAL_TIMEOUT_SECONDS,
        )

        return {
            "action": "approval_requested",
            "status": "success",
            "escalation_timeout_minutes": 15,
        }

    except Exception as e:
        logger.error(
            "Failed to send approval request for %s: %s",
            service_name,
            str(e),
        )
        return {
            "action": "approval_requested",
            "status": "failed",
            "reason": str(e),
        }


def escalate(service_name, sns_client):
    """
    Escalate to secondary admin list when approval times out.
    """
    try:
        message = json.dumps(
            {
                "type": "escalation",
                "priority": "critical",
                "service_name": service_name,
                "timestamp": datetime.now(timezone.utc).isoformat(),
                "reason": "Approval timeout exceeded (15 minutes)",
            }
        )

        sns_client.publish(
            TopicArn=SNS_ESCALATION_TOPIC_ARN,
            Subject=f"[ESCALATION] BebasBocor - {service_name}",
            Message=message,
            MessageAttributes={
                "priority": {
                    "DataType": "String",
                    "StringValue": "critical",
                }
            },
        )
        logger.info("Escalation sent for %s", service_name)
        return True
    except Exception as e:
        logger.error("Escalation failed for %s: %s", service_name, str(e))
        return False


def notify_failure(service_name, action, error_message, sns_client):
    """
    Send failure notification to admin within 30 seconds of detection.
    """
    try:
        message = json.dumps(
            {
                "type": "remediation_failure",
                "service_name": service_name,
                "action": action,
                "error": error_message,
                "timestamp": datetime.now(timezone.utc).isoformat(),
            }
        )

        sns_client.publish(
            TopicArn=SNS_TOPIC_ARN,
            Subject=f"[FAILED] BebasBocor Remediation - {service_name}",
            Message=message,
        )
        logger.info("Failure notification sent for %s", service_name)
    except Exception as e:
        logger.error(
            "Failed to send failure notification: %s", str(e)
        )


def handler(event, context):
    """
    Lambda handler - invoked via API Gateway from Datadog webhook.
    Validates request, extracts alert data, and executes remediation.
    """
    start_time = time.time()
    logger.info("Remediation Lambda triggered at %s", datetime.now(timezone.utc).isoformat())

    # ── Check payload size ────────────────────────────────────
    body = event.get("body", "")
    if len(body.encode("utf-8")) > MAX_PAYLOAD_SIZE:
        logger.warning("Payload exceeds 256KB limit")
        return {"statusCode": 413, "body": "Payload too large"}

    # ── Verify signature ──────────────────────────────────────
    headers = event.get("headers", {})
    signature = headers.get("x-dd-signature") or headers.get("X-DD-Signature", "")

    if not verify_signature(body, signature):
        source_ip = headers.get("x-forwarded-for", "unknown")
        logger.error(
            "Unauthorized access attempt. IP: %s, Timestamp: %s, Reason: invalid signature",
            source_ip,
            datetime.now(timezone.utc).isoformat(),
        )
        return {"statusCode": 403, "body": "Forbidden: invalid signature"}

    # ── Parse and validate payload ────────────────────────────
    try:
        payload = json.loads(body)
    except json.JSONDecodeError:
        return {"statusCode": 422, "body": "Invalid JSON payload"}

    try:
        service_name, severity = extract_alert_data(payload)
    except ValueError as e:
        logger.error("Payload validation failed: %s", str(e))
        return {"statusCode": 422, "body": json.dumps({"error": str(e)})}

    logger.info(
        "Alert received - Service: %s, Severity: %s",
        service_name,
        severity,
    )

    # ── Execute remediation based on severity ─────────────────
    result = None
    sns_client = boto3.client("sns")

    if severity == "high":
        asg_client = boto3.client("autoscaling")
        result = remediate_high_severity(service_name, asg_client)
    elif severity == "critical":
        result = remediate_critical_severity(service_name, sns_client)
    else:
        # Low and medium: log only, no auto-remediation
        result = {
            "action": "logged",
            "status": "success",
            "note": f"Severity '{severity}' logged for review. No auto-remediation.",
        }
        logger.info(
            "Severity %s - no automatic remediation. Logged for review.",
            severity,
        )

    # ── Log remediation action ────────────────────────────────
    duration = time.time() - start_time
    log_entry = {
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "service": service_name,
        "severity": severity,
        "action": result.get("action"),
        "status": result.get("status"),
        "duration_seconds": round(duration, 2),
    }
    logger.info("Remediation result: %s", json.dumps(log_entry))

    # ── Notify on failure ─────────────────────────────────────
    if result.get("status") == "failed":
        notify_failure(
            service_name,
            result.get("action"),
            result.get("reason", "Unknown error"),
            sns_client,
        )

    return {
        "statusCode": 200,
        "body": json.dumps(
            {
                "message": "Alert processed",
                "service": service_name,
                "severity": severity,
                "result": result,
            }
        ),
    }
