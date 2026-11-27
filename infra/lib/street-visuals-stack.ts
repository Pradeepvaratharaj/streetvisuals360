import * as path from 'node:path'
import {
  CfnOutput,
  Duration,
  RemovalPolicy,
  Stack,
  StackProps,
} from 'aws-cdk-lib'
import * as cloudfront from 'aws-cdk-lib/aws-cloudfront'
import * as origins from 'aws-cdk-lib/aws-cloudfront-origins'
import * as ec2 from 'aws-cdk-lib/aws-ec2'
import * as ecs from 'aws-cdk-lib/aws-ecs'
import * as elbv2 from 'aws-cdk-lib/aws-elasticloadbalancingv2'
import * as iam from 'aws-cdk-lib/aws-iam'
import * as logs from 'aws-cdk-lib/aws-logs'
import * as rds from 'aws-cdk-lib/aws-rds'
import * as s3 from 'aws-cdk-lib/aws-s3'
import * as s3deploy from 'aws-cdk-lib/aws-s3-deployment'
import * as secretsmanager from 'aws-cdk-lib/aws-secretsmanager'
import { Construct } from 'constructs'

export class StreetVisualsStack extends Stack {
  constructor(scope: Construct, id: string, props?: StackProps) {
    super(scope, id, props)

    const projectRoot = path.resolve(__dirname, '..', '..')
    const ephemeral = String(this.node.tryGetContext('ephemeral') ?? 'false') === 'true'
    const statefulRemovalPolicy = ephemeral ? RemovalPolicy.DESTROY : RemovalPolicy.SNAPSHOT
    const secretRemovalPolicy = ephemeral ? RemovalPolicy.DESTROY : RemovalPolicy.RETAIN
    const apiDesiredCount = Number(this.node.tryGetContext('apiDesiredCount') ?? 0)
    const publicOrigin = String(this.node.tryGetContext('publicOrigin'))
    const modelBucketName = String(this.node.tryGetContext('modelBucketName'))
    const originVerifyHeader = String(this.node.tryGetContext('originVerifyHeader'))
    if (!Number.isInteger(apiDesiredCount) || apiDesiredCount < 0) {
      throw new Error('apiDesiredCount must be a non-negative integer')
    }

    const vpc = new ec2.Vpc(this, 'Vpc', {
      maxAzs: 2,
      natGateways: 1,
      subnetConfiguration: [
        { name: 'public', subnetType: ec2.SubnetType.PUBLIC, cidrMask: 24 },
        { name: 'application', subnetType: ec2.SubnetType.PRIVATE_WITH_EGRESS, cidrMask: 24 },
        { name: 'database', subnetType: ec2.SubnetType.PRIVATE_ISOLATED, cidrMask: 24 },
      ],
    })
    vpc.addGatewayEndpoint('S3Endpoint', { service: ec2.GatewayVpcEndpointAwsService.S3 })

    const database = new rds.DatabaseInstance(this, 'Database', {
      vpc,
      vpcSubnets: { subnetType: ec2.SubnetType.PRIVATE_ISOLATED },
      engine: rds.DatabaseInstanceEngine.postgres({
        version: rds.PostgresEngineVersion.VER_16_4,
      }),
      credentials: rds.Credentials.fromGeneratedSecret('sv360admin'),
      databaseName: 'streetvisuals360',
      instanceType: ec2.InstanceType.of(ec2.InstanceClass.T4G, ec2.InstanceSize.MEDIUM),
      allocatedStorage: 40,
      maxAllocatedStorage: 200,
      storageEncrypted: true,
      multiAz: false,
      publiclyAccessible: false,
      backupRetention: Duration.days(7),
      deletionProtection: !ephemeral,
      deleteAutomatedBackups: ephemeral,
      removalPolicy: statefulRemovalPolicy,
      cloudwatchLogsExports: ['postgresql', 'upgrade'],
    })
    database.secret?.applyRemovalPolicy(secretRemovalPolicy)

    const backupBucket = new s3.Bucket(this, 'DatabaseBackupBucket', {
      blockPublicAccess: s3.BlockPublicAccess.BLOCK_ALL,
      encryption: s3.BucketEncryption.S3_MANAGED,
      versioned: true,
      enforceSSL: true,
      removalPolicy: ephemeral ? RemovalPolicy.DESTROY : RemovalPolicy.RETAIN,
      autoDeleteObjects: ephemeral,
    })
    const siteBucket = new s3.Bucket(this, 'FrontendBucket', {
      blockPublicAccess: s3.BlockPublicAccess.BLOCK_ALL,
      encryption: s3.BucketEncryption.S3_MANAGED,
      versioned: true,
      enforceSSL: true,
      removalPolicy: ephemeral ? RemovalPolicy.DESTROY : RemovalPolicy.RETAIN,
      autoDeleteObjects: ephemeral,
    })

    const googleApiSecret = new secretsmanager.Secret(this, 'GoogleApiSecret', {
      description: 'Backend Google API key; replace the generated placeholder before enabling integrations',
      generateSecretString: {
        secretStringTemplate: JSON.stringify({ GOOGLE_STREETVIEW_API_KEY: 'replace-me' }),
        generateStringKey: 'rotationNonce',
      },
    })
    const analysisSessionSecret = new secretsmanager.Secret(this, 'AnalysisSessionSecret', {
      generateSecretString: { passwordLength: 64, excludePunctuation: true },
    })
    const inferenceTokenSecret = new secretsmanager.Secret(this, 'InferenceTokenSecret', {
      generateSecretString: { passwordLength: 48, excludePunctuation: true },
    })
    googleApiSecret.applyRemovalPolicy(secretRemovalPolicy)
    analysisSessionSecret.applyRemovalPolicy(secretRemovalPolicy)
    inferenceTokenSecret.applyRemovalPolicy(secretRemovalPolicy)

    const cluster = new ecs.Cluster(this, 'Cluster', { vpc, containerInsightsV2: ecs.ContainerInsights.ENABLED })
    const apiTask = new ecs.FargateTaskDefinition(this, 'ApiTask', {
      cpu: 1024,
      memoryLimitMiB: 2048,
    })
    const apiLogs = new logs.LogGroup(this, 'ApiLogs', {
      retention: logs.RetentionDays.ONE_MONTH,
      removalPolicy: RemovalPolicy.DESTROY,
    })
    const apiImage = ecs.ContainerImage.fromAsset(path.join(projectRoot, 'backend'), {
      file: 'Dockerfile',
    })
    const apiContainer = apiTask.addContainer('Api', {
      image: apiImage,
      logging: ecs.LogDrivers.awsLogs({ logGroup: apiLogs, streamPrefix: 'api' }),
      environment: {
        DB_HOST: database.dbInstanceEndpointAddress,
        DB_PORT: database.dbInstanceEndpointPort,
        DB_NAME: 'streetvisuals360',
        AWS_REGION: this.region,
        AWS_DEFAULT_REGION: this.region,
        NOVA_LITE_AWS_REGION: this.region,
        NOVA_LITE_MODEL_ID: 'apac.amazon.nova-lite-v1:0',
        CORS_ALLOWED_ORIGINS: publicOrigin,
        AI_ANALYSIS_ALLOWED_ORIGINS: publicOrigin,
        AI_ANALYSIS_LOCAL_SESSION_ENABLED: 'false',
        AI_ANALYSIS_SESSION_COOKIE_SECURE: 'true',
        URBAN_ASSET_INFERENCE_ENABLED: 'false',
        ROOFTOP_NOVA_INFERENCE_ENABLED: 'false',
        URBAN_ASSET_MODEL_BUCKET: modelBucketName,
        URBAN_ASSET_MODEL_KEY: 'model/urban_asset/yolo11m_v1/weights_urbanasset/best.pt',
        URBAN_ASSET_MODEL_SHA256: '35344c03e2598c5b6c10e4378931929c9db702bc7aa415e3f63f663f2bbc0b90',
        URBAN_ASSET_MODEL_SIZE_BYTES: '40508460',
        URBAN_ASSET_MODEL_VERSION: 'yolo11m_v1',
      },
      secrets: {
        DB_USER: ecs.Secret.fromSecretsManager(database.secret!, 'username'),
        DB_PASSWORD: ecs.Secret.fromSecretsManager(database.secret!, 'password'),
        GOOGLE_STREETVIEW_API_KEY: ecs.Secret.fromSecretsManager(googleApiSecret, 'GOOGLE_STREETVIEW_API_KEY'),
        GOOGLE_GEOCODING_API_KEY: ecs.Secret.fromSecretsManager(googleApiSecret, 'GOOGLE_STREETVIEW_API_KEY'),
        AI_ANALYSIS_SESSION_SECRET: ecs.Secret.fromSecretsManager(analysisSessionSecret),
        URBAN_ASSET_INFERENCE_TOKEN: ecs.Secret.fromSecretsManager(inferenceTokenSecret),
      },
      healthCheck: {
        command: ['CMD-SHELL', "python -c \"import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/health/live', timeout=3)\" || exit 1"],
        interval: Duration.seconds(30),
        timeout: Duration.seconds(5),
        retries: 3,
        startPeriod: Duration.seconds(30),
      },
    })
    apiContainer.addPortMappings({ containerPort: 8000, protocol: ecs.Protocol.TCP })

    const modelBucket = s3.Bucket.fromBucketName(this, 'ModelBucket', modelBucketName)
    modelBucket.grantRead(apiTask.taskRole)
    apiTask.taskRole.addToPrincipalPolicy(new iam.PolicyStatement({
      actions: ['bedrock:InvokeModel'],
      resources: [
        'arn:aws:bedrock:*::foundation-model/amazon.nova-lite-v1:0',
        `arn:aws:bedrock:*:${this.account}:inference-profile/apac.amazon.nova-lite-v1:0`,
      ],
    }))

    const serviceSecurityGroup = new ec2.SecurityGroup(this, 'ApiSecurityGroup', { vpc, allowAllOutbound: true })
    const apiService = new ecs.FargateService(this, 'ApiService', {
      cluster,
      taskDefinition: apiTask,
      desiredCount: apiDesiredCount,
      assignPublicIp: false,
      vpcSubnets: { subnetType: ec2.SubnetType.PRIVATE_WITH_EGRESS },
      securityGroups: [serviceSecurityGroup],
      enableExecuteCommand: true,
      circuitBreaker: { rollback: true },
      minHealthyPercent: 100,
      maxHealthyPercent: 200,
    })
    database.connections.allowDefaultPortFrom(apiService)

    const alb = new elbv2.ApplicationLoadBalancer(this, 'ApiLoadBalancer', {
      vpc,
      internetFacing: true,
      vpcSubnets: { subnetType: ec2.SubnetType.PUBLIC },
    })
    const listener = alb.addListener('HttpListener', {
      port: 80,
      defaultAction: elbv2.ListenerAction.fixedResponse(403, {
        contentType: 'text/plain',
        messageBody: 'Direct origin access is not allowed',
      }),
    })
    listener.addTargets('ApiTargets', {
      port: 8000,
      protocol: elbv2.ApplicationProtocol.HTTP,
      targets: [apiService],
      priority: 1,
      conditions: [elbv2.ListenerCondition.httpHeader('X-Origin-Verify', [originVerifyHeader])],
      healthCheck: { path: '/health/ready', healthyHttpCodes: '200' },
      deregistrationDelay: Duration.seconds(30),
    })

    const workerTask = new ecs.FargateTaskDefinition(this, 'WorkerTask', {
      cpu: 2048,
      memoryLimitMiB: 8192,
    })
    const workerLogs = new logs.LogGroup(this, 'WorkerLogs', {
      retention: logs.RetentionDays.ONE_WEEK,
      removalPolicy: ephemeral ? RemovalPolicy.DESTROY : RemovalPolicy.RETAIN,
    })
    const workerContainer = workerTask.addContainer('Worker', {
      image: ecs.ContainerImage.fromAsset(path.join(projectRoot, 'backend'), { file: 'Dockerfile.worker' }),
      logging: ecs.LogDrivers.awsLogs({ logGroup: workerLogs, streamPrefix: 'worker' }),
      environment: {
        DB_HOST: database.dbInstanceEndpointAddress,
        DB_PORT: database.dbInstanceEndpointPort,
        DB_NAME: 'streetvisuals360',
        AWS_REGION: this.region,
        AWS_DEFAULT_REGION: this.region,
        NOVA_LITE_AWS_REGION: this.region,
        NOVA_LITE_MODEL_ID: 'apac.amazon.nova-lite-v1:0',
        URBAN_ASSET_INFERENCE_ENABLED: 'false',
        ROOFTOP_NOVA_INFERENCE_ENABLED: 'false',
        URBAN_ASSET_MODEL_BUCKET: modelBucketName,
        URBAN_ASSET_MODEL_KEY: 'model/urban_asset/yolo11m_v1/weights_urbanasset/best.pt',
        URBAN_ASSET_MODEL_SHA256: '35344c03e2598c5b6c10e4378931929c9db702bc7aa415e3f63f663f2bbc0b90',
        URBAN_ASSET_MODEL_SIZE_BYTES: '40508460',
        URBAN_ASSET_MODEL_VERSION: 'yolo11m_v1',
        URBAN_ASSET_DEVICE: 'cpu',
      },
      secrets: {
        DB_USER: ecs.Secret.fromSecretsManager(database.secret!, 'username'),
        DB_PASSWORD: ecs.Secret.fromSecretsManager(database.secret!, 'password'),
        GOOGLE_STREETVIEW_API_KEY: ecs.Secret.fromSecretsManager(googleApiSecret, 'GOOGLE_STREETVIEW_API_KEY'),
        AI_ANALYSIS_SESSION_SECRET: ecs.Secret.fromSecretsManager(analysisSessionSecret),
        URBAN_ASSET_INFERENCE_TOKEN: ecs.Secret.fromSecretsManager(inferenceTokenSecret),
      },
    })
    workerContainer.addUlimits({ name: ecs.UlimitName.NOFILE, softLimit: 65536, hardLimit: 65536 })
    modelBucket.grantRead(workerTask.taskRole)
    workerTask.taskRole.addToPrincipalPolicy(new iam.PolicyStatement({
      actions: ['bedrock:InvokeModel'],
      resources: [
        'arn:aws:bedrock:*::foundation-model/amazon.nova-lite-v1:0',
        `arn:aws:bedrock:*:${this.account}:inference-profile/apac.amazon.nova-lite-v1:0`,
      ],
    }))

    const restoreTask = new ecs.FargateTaskDefinition(this, 'DatabaseRestoreTask', {
      cpu: 1024,
      memoryLimitMiB: 2048,
    })
    const restoreLogs = new logs.LogGroup(this, 'DatabaseRestoreLogs', {
      retention: logs.RetentionDays.ONE_WEEK,
      removalPolicy: ephemeral ? RemovalPolicy.DESTROY : RemovalPolicy.RETAIN,
    })
    restoreTask.addContainer('Restore', {
      image: apiImage,
      command: ['python', 'scripts/restore_database.py'],
      logging: ecs.LogDrivers.awsLogs({ logGroup: restoreLogs, streamPrefix: 'database-restore' }),
      environment: {
        DB_HOST: database.dbInstanceEndpointAddress,
        DB_PORT: database.dbInstanceEndpointPort,
        DB_NAME: 'streetvisuals360',
        DATABASE_BACKUP_BUCKET: backupBucket.bucketName,
      },
      secrets: {
        DB_USER: ecs.Secret.fromSecretsManager(database.secret!, 'username'),
        DB_PASSWORD: ecs.Secret.fromSecretsManager(database.secret!, 'password'),
      },
    })
    backupBucket.grantRead(restoreTask.taskRole)

    const rewriteFunction = new cloudfront.Function(this, 'ApiPathRewrite', {
      code: cloudfront.FunctionCode.fromInline(`
function handler(event) {
  var request = event.request;
  if (request.uri === '/api') request.uri = '/';
  else if (request.uri.indexOf('/api/') === 0) request.uri = request.uri.substring(4);
  return request;
}`),
    })
    const distribution = new cloudfront.Distribution(this, 'Distribution', {
      defaultBehavior: {
        origin: origins.S3BucketOrigin.withOriginAccessControl(siteBucket),
        viewerProtocolPolicy: cloudfront.ViewerProtocolPolicy.REDIRECT_TO_HTTPS,
        responseHeadersPolicy: cloudfront.ResponseHeadersPolicy.SECURITY_HEADERS,
      },
      additionalBehaviors: {
        '/api/*': {
          origin: new origins.HttpOrigin(alb.loadBalancerDnsName, {
            protocolPolicy: cloudfront.OriginProtocolPolicy.HTTP_ONLY,
            customHeaders: { 'X-Origin-Verify': originVerifyHeader },
          }),
          allowedMethods: cloudfront.AllowedMethods.ALLOW_ALL,
          cachePolicy: cloudfront.CachePolicy.CACHING_DISABLED,
          originRequestPolicy: cloudfront.OriginRequestPolicy.ALL_VIEWER_EXCEPT_HOST_HEADER,
          viewerProtocolPolicy: cloudfront.ViewerProtocolPolicy.REDIRECT_TO_HTTPS,
          functionAssociations: [{
            function: rewriteFunction,
            eventType: cloudfront.FunctionEventType.VIEWER_REQUEST,
          }],
        },
      },
      defaultRootObject: 'index.html',
      priceClass: cloudfront.PriceClass.PRICE_CLASS_200,
    })

    new s3deploy.BucketDeployment(this, 'DeployFrontend', {
      destinationBucket: siteBucket,
      sources: [s3deploy.Source.asset(path.join(projectRoot, 'frontend', 'dist'))],
      distribution,
      distributionPaths: ['/*'],
      prune: true,
    })

    new CfnOutput(this, 'ApplicationUrl', { value: `https://${distribution.distributionDomainName}` })
    new CfnOutput(this, 'DeploymentMode', { value: ephemeral ? 'ephemeral' : 'persistent' })
    new CfnOutput(this, 'DatabaseBackupBucketName', { value: backupBucket.bucketName })
    new CfnOutput(this, 'ClusterName', { value: cluster.clusterName })
    new CfnOutput(this, 'ApiServiceName', { value: apiService.serviceName })
    new CfnOutput(this, 'DatabaseRestoreTaskDefinitionArn', { value: restoreTask.taskDefinitionArn })
    new CfnOutput(this, 'WorkerTaskDefinitionArn', { value: workerTask.taskDefinitionArn })
    new CfnOutput(this, 'PrivateSubnetIds', {
      value: vpc.privateSubnets.map((subnet) => subnet.subnetId).join(','),
    })
    new CfnOutput(this, 'ApiSecurityGroupId', { value: serviceSecurityGroup.securityGroupId })
    new CfnOutput(this, 'GoogleApiSecretArn', { value: googleApiSecret.secretArn })
  }
}
