# Stand the demo up and tear it down. Needs AWS credentials: export AWS_PROFILE=<your SSO profile>
TF = terraform -chdir=terraform

.PHONY: init plan up down status

init:
	$(TF) init

plan: init
	$(TF) plan

up: init
	$(TF) apply
	./scripts/put_iq_key.sh

down:
	$(TF) destroy

# Anything tagged project=brkcx-2873 that still exists (empty output means nothing is running)
status:
	aws resourcegroupstaggingapi get-resources --region eu-central-1 \
	  --tag-filters Key=project,Values=brkcx-2873 \
	  --query 'ResourceTagMappingList[].ResourceARN' --output text
