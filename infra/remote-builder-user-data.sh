#!/bin/bash
set -euo pipefail

AWS_REGION=ap-south-1
AWS_ACCOUNT_ID=792037777916
IMAGE_TAG=__IMAGE_TAG__
REPOSITORY_URI="${AWS_ACCOUNT_ID}.dkr.ecr.${AWS_REGION}.amazonaws.com/street-visuals-360"
SOURCE_BUCKET="cdk-hnb659fds-assets-${AWS_ACCOUNT_ID}-${AWS_REGION}"
LOG_PATH="remote-builds/streetvisuals/logs/${IMAGE_TAG}.log"

exec > >(tee -a /var/log/streetvisuals-build.log) 2>&1
finish() {
  result=$?
  echo "Remote image build exit status: ${result}"
  aws s3 cp /var/log/streetvisuals-build.log "s3://${SOURCE_BUCKET}/${LOG_PATH}" --region "$AWS_REGION" || true
  shutdown -h now || true
}
trap finish EXIT

dnf install -y docker unzip
systemctl enable --now docker
mkdir -p /opt/streetvisuals
cd /opt/streetvisuals
aws s3 cp "s3://${SOURCE_BUCKET}/remote-builds/streetvisuals/backend.zip" backend.zip --region "$AWS_REGION"
unzip -q backend.zip

aws ecr get-login-password --region "$AWS_REGION" | docker login --username AWS --password-stdin "${AWS_ACCOUNT_ID}.dkr.ecr.${AWS_REGION}.amazonaws.com"
for component in api worker restore; do
  case "$component" in
    api) dockerfile=Dockerfile ;;
    worker) dockerfile=Dockerfile.worker ;;
    restore) dockerfile=Dockerfile.restore ;;
  esac
  docker build --progress=plain -f "$dockerfile" -t "${REPOSITORY_URI}:${IMAGE_TAG}-${component}" .
  docker push "${REPOSITORY_URI}:${IMAGE_TAG}-${component}"
done
