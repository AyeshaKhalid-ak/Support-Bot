#!/usr/bin/env bash
# =============================================================================
# aws_setup.sh — One-time AWS infrastructure provisioning for Asaar bot
#
# Run this ONCE before the first GitHub Actions deploy.
# It creates all the AWS resources the Lambdas depend on.
#
# Prerequisites:
#   - AWS CLI installed and configured (aws configure)
#   - IAM user must have: Lambda, SQS, SecretsManager, DynamoDB permissions
#   - All API keys ready (Slack, Anthropic, ClickUp, Voyage, DB creds)
#
# Usage:
#   chmod +x scripts/aws_setup.sh
#   ./scripts/aws_setup.sh [staging|production]   # default: staging
#
# What this script creates:
#   1. SQS queue (asaar-events) + DLQ (asaar-events-dlq)
#   2. Secrets in AWS Secrets Manager (5 secrets)
#   3. DynamoDB table (asaar-agent-logs)
#   4. Lambda functions (asaar-dispatcher, asaar-agent) — stub versions
#   5. SQS event source mapping (SQS → asaar-agent Lambda)
#   6. Lambda environment variables
#
# After running this script:
#   - Point your Slack app's Event Subscriptions URL to the API Gateway
#     URL for asaar-dispatcher-{ENV}
#   - Run the first GitHub Actions deploy to push real code
# =============================================================================

set -euo pipefail

ENV="${1:-staging}"
AWS_REGION="${AWS_REGION:-us-east-1}"
ACCOUNT_ID=$(aws sts get-caller-identity --query Account --output text)

# ── Color helpers ─────────────────────────────────────────────────────────────
GREEN='\033[0;32m'
YELLOW='\033[1;33m'
RED='\033[0;31m'
NC='\033[0m'

info()    { echo -e "${GREEN}[INFO]${NC} $*"; }
warn()    { echo -e "${YELLOW}[WARN]${NC} $*"; }
section() { echo -e "\n${GREEN}═══ $* ═══${NC}"; }

# ── Validate environment arg ──────────────────────────────────────────────────
if [[ "$ENV" != "staging" && "$ENV" != "production" ]]; then
  echo -e "${RED}[ERROR]${NC} First argument must be 'staging' or 'production'"
  exit 1
fi

section "Asaar AWS Setup — Environment: ${ENV} | Region: ${AWS_REGION}"
info "Account ID: ${ACCOUNT_ID}"

# =============================================================================
# 1. SQS — Slack events queue + dead letter queue
# =============================================================================
section "1/6  SQS Queues"

DLQ_NAME="asaar-events-dlq-${ENV}"
QUEUE_NAME="asaar-events-${ENV}"

# Create DLQ first
if aws sqs get-queue-url --queue-name "${DLQ_NAME}" --region "${AWS_REGION}" &>/dev/null; then
  warn "DLQ ${DLQ_NAME} already exists — skipping"
  DLQ_URL=$(aws sqs get-queue-url --queue-name "${DLQ_NAME}" --region "${AWS_REGION}" --query QueueUrl --output text)
else
  DLQ_URL=$(aws sqs create-queue \
    --queue-name "${DLQ_NAME}" \
    --attributes '{
      "MessageRetentionPeriod": "1209600"
    }' \
    --region "${AWS_REGION}" \
    --query QueueUrl --output text)
  info "Created DLQ: ${DLQ_URL}"
fi

DLQ_ARN=$(aws sqs get-queue-attributes \
  --queue-url "${DLQ_URL}" \
  --attribute-names QueueArn \
  --region "${AWS_REGION}" \
  --query 'Attributes.QueueArn' --output text)

# Redrive policy: after 3 failures, move to DLQ
REDRIVE_POLICY=$(cat <<EOF
{"deadLetterTargetArn":"${DLQ_ARN}","maxReceiveCount":"3"}
EOF
)

# Create main events queue
if aws sqs get-queue-url --queue-name "${QUEUE_NAME}" --region "${AWS_REGION}" &>/dev/null; then
  warn "Queue ${QUEUE_NAME} already exists — skipping"
  QUEUE_URL=$(aws sqs get-queue-url --queue-name "${QUEUE_NAME}" --region "${AWS_REGION}" --query QueueUrl --output text)
else
  QUEUE_URL=$(aws sqs create-queue \
    --queue-name "${QUEUE_NAME}" \
    --attributes "{
      \"VisibilityTimeout\": \"360\",
      \"MessageRetentionPeriod\": \"86400\",
      \"ReceiveMessageWaitTimeSeconds\": \"20\",
      \"RedrivePolicy\": $(echo ${REDRIVE_POLICY} | python3 -c 'import json,sys; print(json.dumps(sys.stdin.read().strip()))')
    }" \
    --region "${AWS_REGION}" \
    --query QueueUrl --output text)
  info "Created queue: ${QUEUE_URL}"
fi

QUEUE_ARN=$(aws sqs get-queue-attributes \
  --queue-url "${QUEUE_URL}" \
  --attribute-names QueueArn \
  --region "${AWS_REGION}" \
  --query 'Attributes.QueueArn' --output text)

info "Queue ARN: ${QUEUE_ARN}"
info "DLQ ARN:   ${DLQ_ARN}"

# =============================================================================
# 2. Secrets Manager — API keys
# =============================================================================
section "2/6  Secrets Manager"

create_or_update_secret() {
  local secret_id="$1"
  local secret_value="$2"

  if aws secretsmanager describe-secret --secret-id "${secret_id}" --region "${AWS_REGION}" &>/dev/null; then
    aws secretsmanager put-secret-value \
      --secret-id "${secret_id}" \
      --secret-string "${secret_value}" \
      --region "${AWS_REGION}" > /dev/null
    info "Updated secret: ${secret_id}"
  else
    aws secretsmanager create-secret \
      --name "${secret_id}" \
      --secret-string "${secret_value}" \
      --region "${AWS_REGION}" > /dev/null
    info "Created secret: ${secret_id}"
  fi
}

# ── Slack secret ──────────────────────────────────────────────────────────────
# Replace the placeholders below with your real values before running
SLACK_BOT_TOKEN="${SLACK_BOT_TOKEN:-REPLACE_ME_xoxb-...}"
SLACK_SIGNING_SECRET="${SLACK_SIGNING_SECRET:-REPLACE_ME_signing_secret}"

create_or_update_secret "asaar/prod/slack" \
  "{\"bot_token\": \"${SLACK_BOT_TOKEN}\", \"signing_secret\": \"${SLACK_SIGNING_SECRET}\"}"

# ── Anthropic secret ──────────────────────────────────────────────────────────
ANTHROPIC_API_KEY="${ANTHROPIC_API_KEY:-REPLACE_ME_sk-ant-...}"
create_or_update_secret "asaar/prod/anthropic" \
  "{\"api_key\": \"${ANTHROPIC_API_KEY}\"}"

# ── ClickUp secret ────────────────────────────────────────────────────────────
CLICKUP_API_KEY="${CLICKUP_API_KEY:-REPLACE_ME_pk_...}"
create_or_update_secret "asaar/prod/clickup" \
  "{\"api_key\": \"${CLICKUP_API_KEY}\"}"

# ── Voyage AI secret ──────────────────────────────────────────────────────────
VOYAGE_API_KEY="${VOYAGE_API_KEY:-REPLACE_ME_pa-...}"
create_or_update_secret "asaar/prod/voyage" \
  "{\"api_key\": \"${VOYAGE_API_KEY}\"}"

# ── Aurora / pgvector secret ──────────────────────────────────────────────────
# Fill in your Aurora Serverless connection details
DB_HOST="${DB_HOST:-REPLACE_ME_your-cluster.cluster-xxxx.us-east-1.rds.amazonaws.com}"
DB_NAME="${DB_NAME:-asaar_rag}"
DB_USER="${DB_USER:-asaar_user}"
DB_PASSWORD="${DB_PASSWORD:-REPLACE_ME_password}"

create_or_update_secret "asaar/prod/db" \
  "{\"host\": \"${DB_HOST}\", \"dbname\": \"${DB_NAME}\", \"user\": \"${DB_USER}\", \"password\": \"${DB_PASSWORD}\", \"port\": 5432}"

# =============================================================================
# 3. DynamoDB table
# =============================================================================
section "3/6  DynamoDB"

DDB_TABLE="asaar-agent-logs"

if aws dynamodb describe-table --table-name "${DDB_TABLE}" --region "${AWS_REGION}" &>/dev/null; then
  warn "DynamoDB table ${DDB_TABLE} already exists — skipping"
else
  aws dynamodb create-table \
    --table-name "${DDB_TABLE}" \
    --attribute-definitions \
      AttributeName=pk,AttributeType=S \
      AttributeName=sk,AttributeType=S \
    --key-schema \
      AttributeName=pk,KeyType=HASH \
      AttributeName=sk,KeyType=RANGE \
    --billing-mode PAY_PER_REQUEST \
    --region "${AWS_REGION}" > /dev/null

  # Enable TTL on the expires_at attribute (session manager uses this)
  aws dynamodb wait table-exists --table-name "${DDB_TABLE}" --region "${AWS_REGION}"
  aws dynamodb update-time-to-live \
    --table-name "${DDB_TABLE}" \
    --time-to-live-specification "Enabled=true,AttributeName=expires_at" \
    --region "${AWS_REGION}" > /dev/null

  info "Created DynamoDB table: ${DDB_TABLE}"
fi

# =============================================================================
# 4. Lambda — create stub functions (code pushed by CI/CD)
# =============================================================================
section "4/6  Lambda Functions"

# IAM role ARN — update this to your actual Lambda execution role
# To create: IAM → Roles → Create role → Lambda → attach policies below
LAMBDA_ROLE_ARN="arn:aws:iam::${ACCOUNT_ID}:role/asaar-lambda-role"
# Required policies on asaar-lambda-role:
#   AWSLambdaBasicExecutionRole (managed)
#   AmazonDynamoDBFullAccess or scoped DDB policy
#   AmazonSQSFullAccess or scoped SQS policy
#   SecretsManagerReadWrite or scoped SM policy

# Tiny valid zip containing a stub handler — avoids "no deployment package" error
STUB_PY='def lambda_handler(e,c): return {"statusCode":200,"body":"stub"}'
STUB_ZIP="/tmp/asaar_stub_$$.zip"
python3 -c "
import zipfile, os
with zipfile.ZipFile('${STUB_ZIP}', 'w') as z:
    z.writestr('stub.py', '''${STUB_PY}''')
"

create_lambda() {
  local name="$1"
  local handler="$2"
  local timeout="$3"
  local memory="$4"

  if aws lambda get-function --function-name "${name}" --region "${AWS_REGION}" &>/dev/null; then
    warn "Lambda ${name} already exists — skipping creation"
  else
    aws lambda create-function \
      --function-name "${name}" \
      --runtime python3.11 \
      --role "${LAMBDA_ROLE_ARN}" \
      --handler "${handler}" \
      --zip-file "fileb://${STUB_ZIP}" \
      --timeout "${timeout}" \
      --memory-size "${memory}" \
      --region "${AWS_REGION}" > /dev/null
    info "Created Lambda: ${name}"
  fi
}

create_lambda "asaar-dispatcher-${ENV}" "dispatcher.lambda_handler" 10  128
create_lambda "asaar-agent-${ENV}"      "handler.lambda_handler"      300 512

rm -f "${STUB_ZIP}"

# =============================================================================
# 5. Lambda environment variables
# =============================================================================
section "5/6  Lambda Environment Variables"

# ── Dispatcher env vars ────────────────────────────────────────────────────────
aws lambda update-function-configuration \
  --function-name "asaar-dispatcher-${ENV}" \
  --environment "Variables={
    SQS_QUEUE_URL=${QUEUE_URL},
    AWS_REGION=${AWS_REGION}
  }" \
  --region "${AWS_REGION}" > /dev/null

aws lambda wait function-updated \
  --function-name "asaar-dispatcher-${ENV}" \
  --region "${AWS_REGION}"

info "Set env vars on asaar-dispatcher-${ENV}"

# ── Agent (processor) env vars ─────────────────────────────────────────────────
# Fill MONITORED_CHANNELS with your Slack channel IDs (comma-separated)
MONITORED_CHANNELS="${MONITORED_CHANNELS:-C095S3QUDM1,C07U56CGA4W}"
ARHAM_CLICKUP_USER_ID="${ARHAM_CLICKUP_USER_ID:-}"

aws lambda update-function-configuration \
  --function-name "asaar-agent-${ENV}" \
  --environment "Variables={
    AWS_REGION=${AWS_REGION},
    DYNAMODB_TABLE=asaar-agent-logs,
    CLICKUP_WORKSPACE_ID=4636300,
    CLICKUP_ASAAR_SPACE_ID=90182186617,
    CU_LIST_HUBSPOT=901804671074,
    CU_LIST_ALOWARE=901809839737,
    CU_LIST_AUTOMATIONS=901816109511,
    CU_LIST_FAX_FORMS=901805535471,
    CU_LIST_UNCATEGORIZED=901804671074,
    CU_LIST_FEATURES=901816793900,
    CLICKUP_SUPPORT_LIST_IDS=901804671074,901809839737,901805535471,901816109511,901816793900,
    ARHAM_CLICKUP_USER_ID=${ARHAM_CLICKUP_USER_ID},
    MONITORED_CHANNELS=${MONITORED_CHANNELS},
    TENANT_ID=asaar-medical,
    SLACK_REPLY_MODE=thread,
    RAG_CONFIDENCE_THRESHOLD=0.75,
    RAG_TOP_K=5,
    LOG_LEVEL=INFO
  }" \
  --region "${AWS_REGION}" > /dev/null

aws lambda wait function-updated \
  --function-name "asaar-agent-${ENV}" \
  --region "${AWS_REGION}"

info "Set env vars on asaar-agent-${ENV}"

# =============================================================================
# 6. SQS event source mapping (SQS → asaar-agent Lambda)
# =============================================================================
section "6/6  SQS Event Source Mapping"

# Check if a mapping already exists for this function + queue
EXISTING_UUID=$(aws lambda list-event-source-mappings \
  --function-name "asaar-agent-${ENV}" \
  --region "${AWS_REGION}" \
  --query "EventSourceMappings[?EventSourceArn=='${QUEUE_ARN}'].UUID" \
  --output text 2>/dev/null || true)

if [[ -n "${EXISTING_UUID}" ]]; then
  warn "Event source mapping already exists (UUID: ${EXISTING_UUID}) — skipping"
else
  UUID=$(aws lambda create-event-source-mapping \
    --function-name "asaar-agent-${ENV}" \
    --event-source-arn "${QUEUE_ARN}" \
    --batch-size 1 \
    --function-response-types ReportBatchItemFailures \
    --region "${AWS_REGION}" \
    --query UUID --output text)
  info "Created SQS event source mapping: ${UUID}"
fi

# =============================================================================
# Done
# =============================================================================
section "Setup Complete"

cat <<EOF

${GREEN}✅ All AWS resources provisioned for environment: ${ENV}${NC}

Next steps:
  1. ${YELLOW}Fill in real API keys${NC} if any secrets still show REPLACE_ME:
       SLACK_BOT_TOKEN=xoxb-... SLACK_SIGNING_SECRET=... ./scripts/aws_setup.sh ${ENV}

  2. ${YELLOW}Find Arham's ClickUp user ID${NC}:
       curl -s "https://api.clickup.com/api/v2/team/4636300/member" \\
         -H "Authorization: ${CLICKUP_API_KEY}" | python3 -m json.tool
       Then re-run with: ARHAM_CLICKUP_USER_ID=<id> ./scripts/aws_setup.sh ${ENV}

  3. ${YELLOW}Create API Gateway trigger${NC} for asaar-dispatcher-${ENV}:
       AWS Console → Lambda → asaar-dispatcher-${ENV} → Add trigger → API Gateway
       Copy the URL → paste into Slack app → Event Subscriptions → Request URL

  4. ${YELLOW}Run the GitHub Actions deploy${NC} to push real code:
       git push origin ${ENV == "production" and "main" or "staging"}

  5. ${YELLOW}Verify end-to-end${NC}: post a test message in Slack and watch CloudWatch logs:
       aws logs tail /aws/lambda/asaar-dispatcher-${ENV} --follow
       aws logs tail /aws/lambda/asaar-agent-${ENV} --follow

Resource ARNs:
  Queue:  ${QUEUE_ARN}
  DLQ:    ${DLQ_ARN}

EOF
