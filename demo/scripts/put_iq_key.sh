#!/bin/bash
# Store the IQ API key from the repository's local .env in AWS Secrets Manager.
# The value goes over stdin, so it is not visible in the process list or in shell history.
# Usage: AWS_PROFILE=<profile> demo/scripts/put_iq_key.sh
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
PROJECT="${PROJECT:-brkcx-2873}"
REGION="${AWS_REGION:-eu-central-1}"

set -a
. "$ROOT/.env"
set +a
: "${IQ_TOKEN:?IQ_TOKEN is not set in .env}"

printf '%s' "$IQ_TOKEN" | aws secretsmanager put-secret-value \
  --region "$REGION" \
  --secret-id "$PROJECT/iq-api-key" \
  --secret-string file:///dev/stdin \
  --query VersionId --output text
echo "IQ key stored in $PROJECT/iq-api-key ($REGION)"
