#!/usr/bin/env bash
# cloudwatch-alarms.sh — Create CloudWatch alarms for production monitoring.
# Adjust ACCOUNT_ID, CLUSTER_NAME, and SNS_TOPIC_ARN before running.

set -euo pipefail

REGION="us-east-1"
ACCOUNT_ID="REPLACE_ACCOUNT_ID"
CLUSTER_NAME="asaar-cluster"
SERVICE_NAME="asaar-platform-api"
SNS_TOPIC_ARN="arn:aws:sns:us-east-1:${ACCOUNT_ID}:asaar-alerts"

aws cloudwatch put-metric-alarm \
  --alarm-name "asaar-api-5xx-high" \
  --alarm-description "API returning >5% 5xx errors" \
  --metric-name "HTTPCode_Target_5XX_Count" \
  --namespace "AWS/ApplicationELB" \
  --statistic Sum \
  --period 60 \
  --threshold 10 \
  --comparison-operator GreaterThanThreshold \
  --evaluation-periods 3 \
  --alarm-actions "$SNS_TOPIC_ARN" \
  --region "$REGION"

aws cloudwatch put-metric-alarm \
  --alarm-name "asaar-api-cpu-high" \
  --alarm-description "ECS CPU > 80%" \
  --metric-name "CPUUtilization" \
  --namespace "AWS/ECS" \
  --dimensions "Name=ClusterName,Value=${CLUSTER_NAME}" "Name=ServiceName,Value=${SERVICE_NAME}" \
  --statistic Average \
  --period 60 \
  --threshold 80 \
  --comparison-operator GreaterThanThreshold \
  --evaluation-periods 5 \
  --alarm-actions "$SNS_TOPIC_ARN" \
  --region "$REGION"

aws cloudwatch put-metric-alarm \
  --alarm-name "asaar-api-memory-high" \
  --alarm-description "ECS Memory > 85%" \
  --metric-name "MemoryUtilization" \
  --namespace "AWS/ECS" \
  --dimensions "Name=ClusterName,Value=${CLUSTER_NAME}" "Name=ServiceName,Value=${SERVICE_NAME}" \
  --statistic Average \
  --period 60 \
  --threshold 85 \
  --comparison-operator GreaterThanThreshold \
  --evaluation-periods 5 \
  --alarm-actions "$SNS_TOPIC_ARN" \
  --region "$REGION"

aws cloudwatch put-metric-alarm \
  --alarm-name "asaar-rds-connections-high" \
  --alarm-description "RDS DB connection count high" \
  --metric-name "DatabaseConnections" \
  --namespace "AWS/RDS" \
  --statistic Average \
  --period 60 \
  --threshold 80 \
  --comparison-operator GreaterThanThreshold \
  --evaluation-periods 3 \
  --alarm-actions "$SNS_TOPIC_ARN" \
  --region "$REGION"

echo "CloudWatch alarms created."
