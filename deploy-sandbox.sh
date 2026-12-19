#!/usr/bin/env bash
# Deploy without CloudFormation, for locked-down AWS sandboxes
# (for example an AWS Builder Center workshop sandbox) where `sam deploy`,
# DynamoDB and IAM role creation are blocked.
#
# It reuses an existing Lambda execution role that can read/write one S3
# bucket and call Bedrock, and stores data in S3 instead of DynamoDB.
#
# Usage (in CloudShell):
#   ROLE_ARN=arn:aws:iam::...:role/... BUCKET=my-bucket ./deploy-sandbox.sh
set -euo pipefail
R=${AWS_REGION:-us-west-2}
MODEL=${GIFT_IDEAS_MODEL_ID:-us.amazon.nova-lite-v1:0}
ACC=$(aws sts get-caller-identity --query Account --output text)

cd "$(dirname "$0")/src"
rm -f /tmp/fn.zip && zip -qr /tmp/fn.zip app.py draw.py store_s3.py static

FN=$(aws lambda create-function --function-name secret-santa-sorted \
  --runtime python3.12 --architectures arm64 --handler app.handler \
  --role "$ROLE_ARN" --zip-file fileb:///tmp/fn.zip --timeout 25 --memory-size 256 \
  --environment "Variables={STORAGE=s3,BUCKET=$BUCKET,GIFT_IDEAS_MODEL_ID=$MODEL}" \
  --region "$R" --query FunctionArn --output text)
aws lambda wait function-active-v2 --function-name secret-santa-sorted --region "$R"

API=$(aws apigatewayv2 create-api --name secret-santa-sorted --protocol-type HTTP \
  --target "$FN" --region "$R" --query ApiId --output text)
aws lambda add-permission --function-name secret-santa-sorted --statement-id apigw-invoke \
  --action lambda:InvokeFunction --principal apigateway.amazonaws.com \
  --source-arn "arn:aws:execute-api:$R:$ACC:$API/*" --region "$R" >/dev/null

echo "Live at: https://$API.execute-api.$R.amazonaws.com/"
