# Street Visuals 360 AWS deployment

This repository is prepared for deployment in AWS project account
`792037777916`, region `ap-south-1`, using the `streetvisuals-deploy` AWS CLI
profile. Verify the project identity every time; do not rely on a cached session.

The checked-in CDK context selects `ephemeral=false` for a persistent deployment.
RDS deletion protection is enabled and stateful resources are retained or
snapshotted on stack deletion. Keep the local database backup outside the stack.

The CDK stack creates:

- a two-AZ VPC with public task subnets and isolated database subnets;
- private Amazon RDS for PostgreSQL 18.6 with encrypted storage and backups;
- Amazon ECS/Fargate API, one-off inference worker, and database restore tasks;
- an internet-facing ALB protected by an API Gateway verification header;
- a private S3 database-backup bucket;
- API Gateway HTTPS delivery for FastAPI; the frontend is hosted on AWS Amplify;
- Secrets Manager secrets, CloudWatch logs, least-scope model-bucket access, and
  Bedrock Nova Lite invocation permissions.

The API starts at zero tasks on the first deployment. This is intentional: the
existing PostGIS database must be restored and checked before the API starts.
No inference worker runs automatically, and billable inference remains disabled.

## Prerequisites

1. AWS CLI v2 and the `streetvisuals-deploy` profile.
2. Node.js/npm.
3. Prebuilt API, worker, and restore images in the project ECR repository.
4. PostgreSQL client tools (`pg_dump`) compatible with the source database.
5. A restricted Google Maps browser key and a separate restricted backend key.

## 1. Authenticate and verify the target

```powershell
aws login --region ap-south-1 --profile streetvisuals-deploy
aws sts get-caller-identity --profile streetvisuals-deploy
$env:AWS_PROFILE = 'streetvisuals-deploy'
$env:AWS_REGION = 'ap-south-1'
```

The expected project account is `792037777916`. Stop if a different account is returned.

## 2. Build and validate the application

Set `VITE_API_BASE_URL` to the `ApiUrl` stack output when building the
frontend for Amplify. Use a browser key restricted to the Amplify domain.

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

The project was CDK-bootstrapped in `ap-south-1` on 2026-12-20. Verify the
`CDKToolkit` stack before deploying. Bootstrap resources are shared deployment
infrastructure and must not be removed during application teardown.

Generate and retain one random origin-header value outside source control:

```powershell
$originHeader = [Convert]::ToHexString(
  [Security.Cryptography.RandomNumberGenerator]::GetBytes(32)
).ToLowerInvariant()

Set-Location infra
npx cdk bootstrap aws://792037777916/ap-south-1 --profile streetvisuals-deploy
npx cdk diff -c originVerifyHeader=$originHeader -c apiDesiredCount=0 `
  -c publicOrigin=https://main.d1fyzu4ipvuin8.amplifyapp.com `
  -c imageRepositoryName=street-visuals-360 -c imageTag=<published-tag>
```

Inspect the complete diff and expected cost before deploying. Do not use CDK
hotswap or express mode for this production stack.

## 5. First infrastructure deployment

```powershell
npx cdk deploy StreetVisuals360 `
  --profile streetvisuals-deploy `
  --progress events `
  --require-approval broadening `
  -c originVerifyHeader=$originHeader `
  -c apiDesiredCount=0 `
  -c publicOrigin=https://main.d1fyzu4ipvuin8.amplifyapp.com `
  -c imageRepositoryName=street-visuals-360 -c imageTag=<published-tag>
```

Save the stack outputs. The first deployment creates chargeable resources,
including RDS, ALB, API Gateway, and S3. The API remains stopped.

## 6. Configure secrets and restore the database

Replace the generated Google backend placeholder using the
`GoogleApiSecretArn` stack output. Never place the key on the command line where
it can enter shell history; use a temporary JSON file with restricted access or
the Secrets Manager console.

Upload the backup to the `DatabaseBackupBucketName` output:

```powershell
aws s3 cp ..\.tmp\aws-deployment\streetvisuals360.dump `
  s3://<DatabaseBackupBucketName>/initial/streetvisuals360.dump `
  --profile streetvisuals-deploy --region ap-south-1
```

Start the restore task with the output task definition, `TaskSubnetIds`, and
API security group. Override only `DATABASE_BACKUP_KEY`:

```powershell
aws ecs run-task `
  --cluster <ClusterName> `
  --task-definition <DatabaseRestoreTaskDefinitionArn> `
  --launch-type FARGATE `
  --network-configuration "awsvpcConfiguration={subnets=[<subnet-1>,<subnet-2>],securityGroups=[<ApiSecurityGroupId>],assignPublicIp=ENABLED}" `
  --overrides '{"containerOverrides":[{"name":"Restore","environment":[{"name":"DATABASE_BACKUP_KEY","value":"initial/streetvisuals360.dump"}]}]}' `
  --profile streetvisuals-deploy --region ap-south-1
```

The restore program refuses to overwrite a non-empty database. Check its
CloudWatch logs and verify row counts and PostGIS before starting the API.

## 7. Start the API

Use the Amplify origin as `publicOrigin`, keeping the same origin-header value:

```powershell
npx cdk diff `
  -c originVerifyHeader=$originHeader `
  -c publicOrigin=https://main.d1fyzu4ipvuin8.amplifyapp.com `
  -c apiDesiredCount=1 -c imageRepositoryName=street-visuals-360 -c imageTag=<published-tag>

npx cdk deploy StreetVisuals360 `
  --profile streetvisuals-deploy `
  --progress events `
  --require-approval broadening `
  -c originVerifyHeader=$originHeader `
  -c publicOrigin=https://main.d1fyzu4ipvuin8.amplifyapp.com `
  -c apiDesiredCount=1 -c imageRepositoryName=street-visuals-360 -c imageTag=<published-tag>
```

Verify `<ApiUrl>/health/ready`, then test English/Tamil,
Coimbatore primary and Thiruparankundram secondary areas, polygon selection,
Street View, map zoom behavior, and reports.

## Publish the frontend to Amplify

Build with `VITE_API_BASE_URL` set to the `ApiUrl` output. The Amplify app is
`d1fyzu4ipvuin8`, branch `main`. Upload a ZIP containing the *contents* of
`frontend/dist` at its root and start a manual deployment. ZIP entry paths must
use forward slashes (for example, `assets/index.js`); Windows
`Compress-Archive` can write backslashes that cause asset 404 responses.
Verify the homepage and its JavaScript/CSS assets, then test requests to the API.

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

## Persistent deployment teardown

Do not switch the existing persistent stack to `ephemeral=true` for teardown:
that changes deletion behavior for the database, buckets, and secrets. Export
and verify a current database backup first, review the CDK diff and retained
resource policies, then plan deletion of application resources separately. Keep
the `CDKToolkit` bootstrap stack, which is shared deployment infrastructure.
