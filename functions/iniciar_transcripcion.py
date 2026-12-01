"""Arranca el job de Transcribe para la grabación que se subió a raw-events/."""

import json
import os
import re
import time
import unicodedata
from urllib.parse import unquote_plus

import boto3
from botocore.exceptions import ClientError

s3 = boto3.client("s3")
transcribe = boto3.client("transcribe")


def nombre_de_job(key: str, ahora: float | None = None) -> str:
    """Transcribe solo acepta [0-9a-zA-Z._-] y el nombre tiene que ser único en la cuenta."""
    base = os.path.splitext(os.path.basename(key))[0]
    base = unicodedata.normalize("NFKD", base).encode("ascii", "ignore").decode()
    limpio = re.sub(r"[^0-9a-zA-Z._-]+", "-", base).strip("-.") or "charla"
    sello = time.strftime("%Y%m%d-%H%M%S", time.gmtime(ahora))
    return f"{limpio[:150]}-{sello}"


def existe(bucket: str, key: str) -> bool:
    try:
        s3.head_object(Bucket=bucket, Key=key)
        return True
    except ClientError as error:
        if error.response["Error"]["Code"] in ("404", "NoSuchKey", "NotFound"):
            return False
        raise


def handler(event, context):
    bucket = event["detail"]["bucket"]["name"]
    key = event["detail"]["object"]["key"]

    # Si la key llega codificada para URL (espacios como "+"), la decodificamos.
    clave_codificada = False
    if not existe(bucket, key):
        decodificada = unquote_plus(key)
        if decodificada == key or not existe(bucket, decodificada):
            raise FileNotFoundError(f"No encuentro s3://{bucket}/{key}")
        key, clave_codificada = decodificada, True

    job = nombre_de_job(key)
    transcript_key = f"transcripts/{job}.json"
    parametros = {
        "TranscriptionJobName": job,
        "Media": {"MediaFileUri": f"s3://{bucket}/{key}"},
        "LanguageCode": os.environ["IDIOMA"],
        "OutputBucketName": bucket,
        "OutputKey": transcript_key,
    }
    if os.environ.get("VOCABULARIO"):
        parametros["Settings"] = {"VocabularyName": os.environ["VOCABULARIO"]}
    transcribe.start_transcription_job(**parametros)

    salida = {
        "bucket": bucket,
        "key": key,
        "jobName": job,
        "transcriptKey": transcript_key,
        "claveCodificada": clave_codificada,
    }
    print(json.dumps(salida))
    return salida
