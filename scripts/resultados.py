"""Junta los números de una corrida: tiempos, tokens, costo estimado y preguntas descartadas.

Uso: python scripts/resultados.py [--ejecucion ARN]
Sin --ejecucion, toma la última ejecución del pipeline.
"""

import argparse
import json
import math

import boto3

STACK = "CharlaAExamen"

# Precios en USD. Verificá los vigentes para tu región en las páginas de precios de
# Amazon Transcribe y Amazon Bedrock: los de Claude en Bedrock pueden no coincidir
# con los de la API de Anthropic.
PRECIO_TRANSCRIBE_POR_MINUTO = 0.024
PRECIO_POR_MILLON_DE_TOKENS = {  # (entrada, salida), perfiles regionales "us."
    "us.anthropic.claude-haiku-4-5-20251001-v1:0": (1.10, 5.50),
    "us.anthropic.claude-sonnet-4-6": (3.30, 16.50),
}
PRECIO_GROUNDING_POR_1000_UNIDADES = 0.10  # una unidad de texto = hasta 1000 caracteres

cfn = boto3.client("cloudformation")
sfn = boto3.client("stepfunctions")
s3 = boto3.client("s3")
transcribe = boto3.client("transcribe")


def salidas_del_stack() -> dict:
    salidas = cfn.describe_stacks(StackName=STACK)["Stacks"][0]["Outputs"]
    return {s["OutputKey"]: s["OutputValue"] for s in salidas}


def historial(arn: str) -> list[dict]:
    eventos, token = [], None
    while True:
        pagina = sfn.get_execution_history(executionArn=arn, maxResults=1000, **({"nextToken": token} if token else {}))
        eventos += pagina["events"]
        token = pagina.get("nextToken")
        if not token:
            return eventos


def segundos_activos(eventos: list[dict]) -> float:
    """Tiempo que la ejecución estuvo corriendo. Si falló y se relanzó con redrive,
    no cuenta el tiempo que estuvo parada entre la falla y el relanzamiento."""
    total, desde = 0.0, None
    for e in eventos:
        if e["type"] in ("ExecutionStarted", "ExecutionRedriven"):
            desde = e["timestamp"]
        elif e["type"] in ("ExecutionSucceeded", "ExecutionFailed", "ExecutionTimedOut", "ExecutionAborted") and desde:
            total += (e["timestamp"] - desde).total_seconds()
            desde = None
    return total


def leer_json(bucket: str, key: str):
    return json.loads(s3.get_object(Bucket=bucket, Key=key)["Body"].read())


def minutos(segundos: float) -> str:
    return f"{segundos / 60:.1f} min"


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--ejecucion", help="ARN de la ejecución (por defecto, la última)")
    args = parser.parse_args()

    salidas = salidas_del_stack()
    bucket = salidas["Bucket"]
    arn = args.ejecucion or sfn.list_executions(stateMachineArn=salidas["StateMachineArn"], maxResults=1)["executions"][0]["executionArn"]
    ejecucion = sfn.describe_execution(executionArn=arn)
    if ejecucion["status"] != "SUCCEEDED":
        raise SystemExit(f"La ejecución terminó en {ejecucion['status']}: mirala en la consola de Step Functions.")

    salida = json.loads(ejecucion["output"])
    job = salida["jobName"]
    eventos = historial(arn)
    consultas = sum(
        1 for e in eventos
        if e["type"] == "TaskStateEntered" and e["stateEnteredEventDetails"]["name"] == "Consultar estado"
    )

    trabajo = transcribe.get_transcription_job(TranscriptionJobName=job)["TranscriptionJob"]
    segundos_transcribe = (trabajo["CompletionTime"] - trabajo["StartTime"]).total_seconds()
    transcript = leer_json(bucket, f"transcripts/{job}.json")
    tiempos = [float(i["end_time"]) for i in transcript["results"]["items"] if "end_time" in i]
    segundos_audio = max(tiempos) if tiempos else 0.0

    metricas = [
        leer_json(bucket, o["Key"])
        for o in s3.list_objects_v2(Bucket=bucket, Prefix=f"metrics/{job}/").get("Contents", [])
    ]
    costo_bedrock, tokens = 0.0, {}
    for m in metricas:
        entrada, salida_tokens = tokens.get(m["modelo"], (0, 0))
        tokens[m["modelo"]] = (entrada + m["input_tokens"], salida_tokens + m["output_tokens"])
    for modelo, (entrada, salida_tokens) in tokens.items():
        precio = PRECIO_POR_MILLON_DE_TOKENS.get(modelo)
        if precio is None:
            print(f"(sin precio cargado para {modelo})")
            continue
        costo_bedrock += entrada / 1e6 * precio[0] + salida_tokens / 1e6 * precio[1]

    examen = next((m for m in metricas if m["etapa"] == "examen"), {})
    unidades = math.ceil(examen.get("caracteres_grounding", 0) / 1000)
    costo_grounding = unidades / 1000 * PRECIO_GROUNDING_POR_1000_UNIDADES
    costo_transcribe = segundos_audio / 60 * PRECIO_TRANSCRIBE_POR_MINUTO
    total = costo_transcribe + costo_bedrock + costo_grounding

    print(f"\nJob: {job}\n")
    print("| | |\n|---|---|")
    print(f"| Duración de la charla | {minutos(segundos_audio)} |")
    print(f"| Palabras transcriptas | {len(transcript['results']['transcripts'][0]['transcript'].split())} |")
    print(f"| Bloques | {salida['bloques']['bloques']} |")
    print(f"| Tiempo de Transcribe | {minutos(segundos_transcribe)} ({consultas} consultas de estado) |")
    print(f"| Tiempo total del pipeline | {minutos(segundos_activos(eventos))} |")
    for modelo, (entrada, salida_tokens) in tokens.items():
        print(f"| Tokens {modelo} | {entrada:,} de entrada / {salida_tokens:,} de salida |")
    print(
        f"| Costo estimado | {total:.2f} USD: Transcribe {costo_transcribe:.2f}, "
        f"Bedrock {costo_bedrock:.3f}, grounding {costo_grounding:.3f} |"
    )
    print(
        f"| Preguntas | {examen.get('generadas', '?')} generadas, {examen.get('aceptadas', '?')} aceptadas, "
        f"{examen.get('descartadas', '?')} descartadas |"
    )

    if "cobertura" in examen:
        cubiertos = sum(1 for n in examen["cobertura"] if n)
        print(f"| Bloques con preguntas | {cubiertos} de {len(examen['cobertura'])} (por bloque: {examen['cobertura']}) |")

    descartadas = leer_json(bucket, f"reports/{job}/examen-descartadas.json")
    if descartadas:
        print("\nPreguntas descartadas:")
        for d in descartadas:
            puntaje = d["pregunta"].get("grounding")
            extra = f" (grounding {puntaje:.2f})" if isinstance(puntaje, (int, float)) else ""
            print(f"- {d['pregunta']['enunciado']} -> {d['motivo']}{extra}")

    print(f"\nMateriales: s3://{bucket}/published-materials/{job}/")


if __name__ == "__main__":
    main()
