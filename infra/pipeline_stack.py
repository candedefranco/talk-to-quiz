from pathlib import Path

from aws_cdk import (
    CfnOutput,
    Duration,
    RemovalPolicy,
    Stack,
    aws_bedrock as bedrock,
    aws_events as events,
    aws_events_targets as targets,
    aws_iam as iam,
    aws_lambda as lambda_,
    aws_logs as logs,
    aws_s3 as s3,
    aws_stepfunctions as sfn,
    aws_stepfunctions_tasks as tasks,
)
from constructs import Construct

RAIZ = Path(__file__).resolve().parent.parent
LAYER = RAIZ / "layers" / "build"

# Errores del SDK de Anthropic que vale la pena reintentar. Step Functions los ve
# por el nombre de la clase de la excepción que levanta la Lambda.
ERRORES_REINTENTABLES = [
    "RateLimitError",
    "OverloadedError",
    "ServiceUnavailableError",
    "InternalServerError",
    "APITimeoutError",
    "APIConnectionError",
]


class PipelineStack(Stack):
    def __init__(self, scope: Construct, construct_id: str, **kwargs) -> None:
        super().__init__(scope, construct_id, **kwargs)
        ctx = self.node.try_get_context

        if not LAYER.exists():
            raise SystemExit("Falta la layer de dependencias: corré scripts/build_layer.sh antes de cdk synth/deploy.")

        bucket = s3.Bucket(
            self,
            "Materiales",
            event_bridge_enabled=True,
            block_public_access=s3.BlockPublicAccess.BLOCK_ALL,
            encryption=s3.BucketEncryption.S3_MANAGED,
            enforce_ssl=True,
            removal_policy=RemovalPolicy.DESTROY,
            auto_delete_objects=True,
        )

        guardrail = bedrock.CfnGuardrail(
            self,
            "Grounding",
            name="charla-a-examen-grounding",
            description="Descarta preguntas del examen que no estén fundamentadas en la charla.",
            blocked_input_messaging="Entrada bloqueada por el guardrail.",
            blocked_outputs_messaging="Pregunta sin fundamento en la charla.",
            contextual_grounding_policy_config=bedrock.CfnGuardrail.ContextualGroundingPolicyConfigProperty(
                filters_config=[
                    bedrock.CfnGuardrail.ContextualGroundingFilterConfigProperty(
                        type="GROUNDING", threshold=float(ctx("umbralGrounding"))
                    )
                ]
            ),
        )
        guardrail_version = bedrock.CfnGuardrailVersion(
            self, "GroundingVersion", guardrail_identifier=guardrail.attr_guardrail_id
        )

        dependencias = lambda_.LayerVersion(
            self,
            "Dependencias",
            code=lambda_.Code.from_asset(str(LAYER)),
            compatible_runtimes=[lambda_.Runtime.PYTHON_3_13],
            compatible_architectures=[lambda_.Architecture.ARM_64],
            description="anthropic[bedrock] y pydantic",
        )
        codigo = lambda_.Code.from_asset(str(RAIZ / "functions"), exclude=["__pycache__", "*.pyc"])

        def funcion(nombre: str, handler: str, timeout: Duration, env: dict | None = None) -> lambda_.Function:
            return lambda_.Function(
                self,
                nombre,
                runtime=lambda_.Runtime.PYTHON_3_13,
                architecture=lambda_.Architecture.ARM_64,
                handler=handler,
                code=codigo,
                layers=[dependencias],
                timeout=timeout,
                memory_size=512,
                environment={"BUCKET": bucket.bucket_name, **(env or {})},
                log_group=logs.LogGroup(
                    self,
                    f"{nombre}Logs",
                    retention=logs.RetentionDays.ONE_MONTH,
                    removal_policy=RemovalPolicy.DESTROY,
                ),
            )

        # Los modelos se llaman por perfil de inferencia entre regiones (us.anthropic...): el rol
        # necesita permiso sobre el perfil y sobre el modelo base en cada región a la que enruta.
        perfiles = sorted({ctx("modeloExtraccion"), ctx("modeloRedaccion")})
        claude_en_bedrock = iam.PolicyStatement(
            actions=["bedrock:InvokeModel"],
            resources=[f"arn:aws:bedrock:{self.region}:{self.account}:inference-profile/{p}" for p in perfiles]
            + [f"arn:aws:bedrock:*::foundation-model/{p.split('.', 1)[1]}" for p in perfiles],
        )

        iniciar = funcion(
            "IniciarTranscripcion",
            "iniciar_transcripcion.handler",
            Duration.seconds(30),
            {"IDIOMA": ctx("idiomaTranscripcion"), "VOCABULARIO": ctx("vocabulario") or ""},
        )
        bucket.grant_read(iniciar, "raw-events/*")
        bucket.grant_put(iniciar, "transcripts/*")
        iniciar.add_to_role_policy(iam.PolicyStatement(actions=["transcribe:StartTranscriptionJob"], resources=["*"]))

        dividir = funcion("DividirBloques", "dividir_bloques.handler", Duration.minutes(1))
        bucket.grant_read(dividir, "transcripts/*")
        bucket.grant_put(dividir, "chunks/*")

        extraer = funcion(
            "ExtraerPuntos", "extraer_puntos.handler", Duration.minutes(5), {"MODELO": ctx("modeloExtraccion")}
        )
        bucket.grant_read(extraer, "chunks/*")
        bucket.grant_put(extraer, "extractions/*")
        bucket.grant_put(extraer, "metrics/*")
        extraer.add_to_role_policy(claude_en_bedrock)

        redactar = funcion(
            "RedactarApunte", "redactar_apunte.handler", Duration.minutes(10), {"MODELO": ctx("modeloRedaccion")}
        )
        bucket.grant_read(redactar, "extractions/*")
        bucket.grant_put(redactar, "published-materials/*")
        bucket.grant_put(redactar, "metrics/*")
        redactar.add_to_role_policy(claude_en_bedrock)

        examen = funcion(
            "GenerarExamen",
            "generar_examen.handler",
            Duration.minutes(15),
            {
                "MODELO": ctx("modeloRedaccion"),
                "CANTIDAD_PREGUNTAS": str(ctx("cantidadPreguntas")),
                "GUARDRAIL_ID": guardrail.attr_guardrail_id,
                "GUARDRAIL_VERSION": guardrail_version.attr_version,
            },
        )
        bucket.grant_read(examen, "chunks/*")
        bucket.grant_read(examen, "extractions/*")
        for prefijo in ("published-materials/*", "reports/*", "metrics/*"):
            bucket.grant_put(examen, prefijo)
        examen.add_to_role_policy(claude_en_bedrock)
        examen.add_to_role_policy(
            iam.PolicyStatement(actions=["bedrock:ApplyGuardrail"], resources=[guardrail.attr_guardrail_arn])
        )

        # ---- máquina de estados ----
        def invocar(id_: str, fn: lambda_.Function, **kwargs) -> tasks.LambdaInvoke:
            return tasks.LambdaInvoke(self, id_, lambda_function=fn, payload_response_only=True, **kwargs)

        def con_reintentos(tarea: tasks.LambdaInvoke) -> tasks.LambdaInvoke:
            tarea.add_retry(
                errors=ERRORES_REINTENTABLES, interval=Duration.seconds(4), max_attempts=4, backoff_rate=2.0
            )
            return tarea

        iniciar_t = invocar("Iniciar transcripcion", iniciar)
        esperar = sfn.Wait(self, "Esperar transcripcion", time=sfn.WaitTime.duration(Duration.seconds(30)))
        consultar = tasks.CallAwsService(
            self,
            "Consultar estado",
            service="transcribe",
            action="getTranscriptionJob",
            parameters={"TranscriptionJobName": sfn.JsonPath.string_at("$.jobName")},
            iam_resources=["*"],
            result_selector={"estado": sfn.JsonPath.string_at("$.TranscriptionJob.TranscriptionJobStatus")},
            result_path="$.job",
        )
        fallo = sfn.Fail(self, "Fallo la transcripcion", error="TranscripcionFallida", cause="Transcribe no pudo procesar la grabación")

        dividir_t = invocar("Dividir en bloques", dividir, result_path="$.bloques")

        mapa = sfn.Map(
            self,
            "Extraer por bloque",
            items_path="$.bloques.chunkKeys",
            max_concurrency=3,
            item_selector={
                "bucket": sfn.JsonPath.string_at("$.bucket"),
                "jobName": sfn.JsonPath.string_at("$.jobName"),
                "chunkKey": sfn.JsonPath.string_at("$$.Map.Item.Value"),
                "indice": sfn.JsonPath.number_at("$$.Map.Item.Index"),
            },
            result_path="$.extracciones",
        )
        mapa.item_processor(con_reintentos(invocar("Extraer puntos", extraer)))

        generar = sfn.Parallel(self, "Apunte y examen", result_path="$.resultados")
        generar.branch(con_reintentos(invocar("Redactar apunte", redactar)))
        generar.branch(con_reintentos(invocar("Generar examen", examen)))

        termino = (
            sfn.Choice(self, "Termino la transcripcion?")
            .when(sfn.Condition.string_equals("$.job.estado", "COMPLETED"), dividir_t.next(mapa).next(generar))
            .when(sfn.Condition.string_equals("$.job.estado", "FAILED"), fallo)
            .otherwise(esperar)
        )
        definicion = iniciar_t.next(esperar).next(consultar).next(termino)

        maquina = sfn.StateMachine(
            self,
            "Pipeline",
            state_machine_name="charla-a-examen",
            definition_body=sfn.DefinitionBody.from_chainable(definicion),
            timeout=Duration.hours(3),
        )

        regla = events.Rule(
            self,
            "GrabacionSubida",
            event_pattern=events.EventPattern(
                source=["aws.s3"],
                detail_type=["Object Created"],
                detail={"bucket": {"name": [bucket.bucket_name]}, "object": {"key": [{"prefix": "raw-events/"}]}},
            ),
        )
        regla.add_target(targets.SfnStateMachine(maquina))

        CfnOutput(self, "Bucket", value=bucket.bucket_name)
        CfnOutput(self, "StateMachineArn", value=maquina.state_machine_arn)
        CfnOutput(self, "GuardrailId", value=guardrail.attr_guardrail_id)
