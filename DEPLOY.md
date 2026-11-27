# Street Visuals 360 AWS deployment

This repository is prepared for a production-style deployment in AWS account
`899810483626`, region `ap-south-1`, using the `farmwiseai` IAM Identity Center
profile. Verify the account every time; do not rely on a cached session.

The checked-in CDK context currently selects `ephemeral=true`. In this mode,
termination protection is disabled and application-owned RDS, S3 objects,
Secrets Manager secrets, and log groups are deleted by `cdk destroy`. Keep the
local database backup outside the stack. Set `ephemeral=false` only for a
persistent deployment that requires retained state and deletion protection.

The CDK stack creates:

- a two-AZ VPC with one NAT gateway;
- private Amazon RDS for PostgreSQL 16 with encrypted storage and backups;
- Amazon ECS/Fargate API, one-off inference worker, and database restore tasks;
- an internet-facing ALB protected by a CloudFront-only verification header;
- private S3 frontend and database-backup buckets;
- CloudFront HTTPS delivery, including `/api/*` routing to FastAPI;
- Secrets Manager secrets, CloudWatch logs, least-scope model-bucket access, and
  Bedrock Nova Lite invocation permissions.

The API starts at zero tasks on the first deployment. This is intentional: the
existing PostGIS database must be restored and checked before the API starts.
No inference worker runs automatically, and billable inference remains disabled.

## Prerequisites

1. AWS CLI v2 and the `farmwiseai` SSO profile.
2. Node.js/npm.
3. Docker Desktop with the Linux container engine running. Docker is required to
   build and publish the API and worker images.
4. PostgreSQL client tools (`pg_dump`) compatible with the source database.
5. A restricted Google Maps browser key and a separate restricted backend key.

Docker Desktop is installed per-user at
`C:\Users\prade\AppData\Local\Programs\DockerDesktop` and its Linux engine is
running. Add its CLI directory to the current shell before deployment:

```powershell
$env:Path = "C:\Users\prade\AppData\Local\Programs\DockerDesktop\resources\bin;$env:Path"
docker version
```

## 1. Authenticate and verify the target

```powershell
aws sso login --profile farmwiseai
aws sts get-caller-identity --profile farmwiseai
$env:AWS_PROFILE = 'farmwiseai'
$env:AWS_REGION = 'ap-south-1'
```

The expected account is `899810483626`. Stop if a different account is returned.

## 2. Build and validate the application

Create `frontend/.env.production.local` from
`frontend/.env.production.example`, insert the restricted browser key, and keep
`VITE_API_BASE_URL=/api`.

```powershell
Set-Location frontend
npm ci
npm run lint
npm run build

Set-Location ..\infra
npm ci
npm run build
npm run synth
```

Do not put backend credentials in any `VITE_*` variable: Vite embeds those values
in the browser bundle.

## 3. Create a current database backup

Back up the database immediately before the maintenance window. The command
below expects the local `PG*` variables to be set securely in the current shell.

```powershell
New-Item -ItemType Directory -Force .tmp\aws-deployment | Out-Null
pg_dump --format=custom --no-owner --no-acl --file=.tmp\aws-deployment\streetvisuals360.dump
pg_restore --list .tmp\aws-deployment\streetvisuals360.dump | Select-Object -First 20
```

The backup must contain the `study_areas` and `roads` tables, both the Coimbatore
primary boundary and the Thiruparankundram secondary boundary, and the required
observation data. Do not deploy from an old backup.

## 4. Bootstrap CDK and review the change set

The account is not currently CDK-bootstrapped in `ap-south-1`, and the current
SSO role cannot access the bootstrap parameter. An AWS administrator must either
bootstrap the account or provide an approved pre-existing deployment role and
asset repositories. Bootstrap creates shared account resources; do not attempt
it with this restricted role or remove an administrator-managed bootstrap stack.

Generate and retain one random origin-header value outside source control:

```powershell
$originHeader = [Convert]::ToHexString(
  [Security.Cryptography.RandomNumberGenerator]::GetBytes(32)
).ToLowerInvariant()

Set-Location infra
npx cdk bootstrap aws://899810483626/ap-south-1 --profile farmwiseai
npx cdk diff -c originVerifyHeader=$originHeader -c apiDesiredCount=0
```

Inspect the complete diff and expected cost before deploying. Do not use CDK
hotswap or express mode for this production stack.

## 5. First infrastructure deployment

```powershell
npx cdk deploy StreetVisuals360 `
  --profile farmwiseai `
  --progress events `
  --require-approval broadening `
  -c originVerifyHeader=$originHeader `
  -c apiDesiredCount=0
```

Save the stack outputs. The first deployment creates chargeable resources,
including RDS, ALB, NAT Gateway, CloudFront, and S3. The API remains stopped.

## 6. Configure secrets and restore the database

Replace the generated Google backend placeholder using the
`GoogleApiSecretArn` stack output. Never place the key on the command line where
it can enter shell history; use a temporary JSON file with restricted access or
the Secrets Manager console.

Upload the backup to the `DatabaseBackupBucketName` output:

```powershell
aws s3 cp ..\.tmp\aws-deployment\streetvisuals360.dump `
  s3://<DatabaseBackupBucketName>/initial/streetvisuals360.dump `
  --profile farmwiseai --region ap-south-1
```

Start the restore task with the output task definition, private subnet IDs, and
API security group. Override only `DATABASE_BACKUP_KEY`:

```powershell
aws ecs run-task `
  --cluster <ClusterName> `
  --task-definition <DatabaseRestoreTaskDefinitionArn> `
  --launch-type FARGATE `
  --network-configuration "awsvpcConfiguration={subnets=[<subnet-1>,<subnet-2>],securityGroups=[<ApiSecurityGroupId>],assignPublicIp=DISABLED}" `
  --overrides '{"containerOverrides":[{"name":"Restore","environment":[{"name":"DATABASE_BACKUP_KEY","value":"initial/streetvisuals360.dump"}]}]}' `
  --profile farmwiseai --region ap-south-1
```

The restore program refuses to overwrite a non-empty database. Check its
CloudWatch logs and verify row counts and PostGIS before starting the API.

## 7. Start the API

Use the CloudFront `ApplicationUrl` output as `publicOrigin`, keeping the same
origin-header value:

```powershell
npx cdk diff `
  -c originVerifyHeader=$originHeader `
  -c publicOrigin=https://<cloudfront-domain> `
  -c apiDesiredCount=1

npx cdk deploy StreetVisuals360 `
  --profile farmwiseai `
  --progress events `
  --require-approval broadening `
  -c originVerifyHeader=$originHeader `
  -c publicOrigin=https://<cloudfront-domain> `
  -c apiDesiredCount=1
```

Verify `https://<cloudfront-domain>/api/health/ready`, then test English/Tamil,
Coimbatore primary and Thiruparankundram secondary areas, polygon selection,
Street View, map zoom behavior, and reports.

## Authentication limitation before public launch

The current privileged-analysis session endpoint intentionally supports local
development only. The production stack keeps it disabled. Read-only website
features can be deployed, but mutation and billable analysis actions must not be
opened publicly until Cognito or another approved user-authentication flow is
integrated. Do not weaken the loopback check or expose a bootstrap token in the
frontend.

## Worker safety

The worker is a task definition, not a continuously running service. Start it
only with an explicit run ID, job cap, concurrency, and `--execute` after
reviewing coverage, authorization, provider terms, and estimated request cost.
Its default command is `--help`, and inference remains disabled in the task
environment until deliberately enabled.

## Final operational checks

- Configure AWS Budgets and billing alerts before enabling ongoing workloads.
- Restrict Google keys to their exact frontend/backend use and deployed domains.
- Confirm Bedrock model access in `ap-south-1` and estimate each batch.
- Configure a custom domain and ACM certificate before an official public launch.
- Retain RDS snapshots, database backups, and Secrets Manager secrets.
- Review CloudWatch logs and alarms without logging keys, cookies, image URLs, or
  sensitive request payloads.

## Temporary deployment teardown

Confirm the deployment identity has both create and delete permissions before
starting. After the application has been tested and its evidence recorded, keep
the local database backup and destroy the application stack:

```powershell
Set-Location infra
$env:Path = "C:\Users\prade\AppData\Local\Programs\DockerDesktop\resources\bin;$env:Path"
npx cdk destroy StreetVisuals360 `
  --profile farmwiseai `
  --force `
  -c ephemeral=true `
  -c originVerifyHeader=$originHeader
```

Then verify that the `StreetVisuals360` CloudFormation stack is gone and that no
application-owned RDS instance, NAT gateway, load balancer, CloudFront
distribution, ECS task/service, S3 bucket, secret, or log group remains. The
administrator-managed `CDKToolkit` stack, if one is provided, is shared deployment
infrastructure and must not be deleted as part of this application teardown.
