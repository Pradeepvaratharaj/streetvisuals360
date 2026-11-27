#!/usr/bin/env node
import * as cdk from 'aws-cdk-lib'
import { StreetVisualsStack } from '../lib/street-visuals-stack'

const app = new cdk.App()
const ephemeral = String(app.node.tryGetContext('ephemeral') ?? 'false') === 'true'

new StreetVisualsStack(app, 'StreetVisuals360', {
  env: {
    account: process.env.CDK_DEFAULT_ACCOUNT,
    region: process.env.CDK_DEFAULT_REGION ?? 'ap-south-1',
  },
  terminationProtection: !ephemeral,
  description: 'Street Visuals 360 production infrastructure',
})
