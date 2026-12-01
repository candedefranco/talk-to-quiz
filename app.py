#!/usr/bin/env python3
import aws_cdk as cdk

from infra.pipeline_stack import PipelineStack

app = cdk.App()
PipelineStack(app, "CharlaAExamen", description="De la grabación al examen: Transcribe + Step Functions + Bedrock")
app.synth()
