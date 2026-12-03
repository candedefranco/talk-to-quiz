"""Utilidades compartidas por las Lambdas del pipeline."""

import json
import os

import boto3
from anthropic import AnthropicBedrock

s3 = boto3.client("s3")

_claude = None


def claude() -> AnthropicBedrock:
    """Cliente de Claude en Amazon Bedrock (InvokeModel). Toma la región y las credenciales de la Lambda."""
    global _claude
    if _claude is None:
        # Los reintentos los maneja Step Functions: el SDK no reintenta por su cuenta.
        _claude = AnthropicBedrock(aws_region=os.environ["AWS_REGION"], max_retries=0, timeout=600)
    return _claude


class RespuestaIncompleta(Exception):
    """El modelo se negó a responder o la respuesta se cortó."""


def verificar(respuesta) -> None:
    if respuesta.stop_reason == "refusal":
        detalle = getattr(respuesta, "stop_details", None)
        raise RespuestaIncompleta(f"El modelo se negó a responder: {detalle}")
    if respuesta.stop_reason == "max_tokens":
        raise RespuestaIncompleta("La respuesta se cortó por max_tokens")


def texto_de(respuesta) -> str:
    return "".join(b.text for b in respuesta.content if b.type == "text")


def leer_texto(bucket: str, key: str) -> str:
    return s3.get_object(Bucket=bucket, Key=key)["Body"].read().decode("utf-8")


def leer_json(bucket: str, key: str):
    return json.loads(leer_texto(bucket, key))


def guardar_texto(bucket: str, key: str, texto: str, tipo: str = "text/plain; charset=utf-8") -> None:
    s3.put_object(Bucket=bucket, Key=key, Body=texto.encode("utf-8"), ContentType=tipo)


def guardar_json(bucket: str, key: str, datos) -> None:
    guardar_texto(bucket, key, json.dumps(datos, ensure_ascii=False, indent=2), "application/json")


def registrar_uso(bucket: str, job: str, etapa: str, respuesta, extra: dict | None = None) -> dict:
    """Guarda los tokens de cada llamada al modelo, para calcular el costo por charla."""
    uso = {
        "etapa": etapa,
        "modelo": os.environ.get("MODELO", respuesta.model),
        "input_tokens": respuesta.usage.input_tokens,
        "output_tokens": respuesta.usage.output_tokens,
        **(extra or {}),
    }
    guardar_json(bucket, f"metrics/{job}/{etapa}.json", uso)
    print(json.dumps(uso))
    return uso
