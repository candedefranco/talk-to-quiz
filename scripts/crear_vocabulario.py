"""Crea (o actualiza) el vocabulario personalizado de Transcribe y espera a que esté listo.

Uso: python scripts/crear_vocabulario.py [--nombre aws-tech-events-vocab] [--idioma es-US]
Usa la región configurada en tu AWS CLI: tiene que ser la misma del stack.
"""

import argparse
import time
from pathlib import Path

import boto3
from botocore.exceptions import ClientError

ARCHIVO = Path(__file__).resolve().parent.parent / "vocabulario" / "aws-tech-events.txt"


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--nombre", default="aws-tech-events-vocab")
    parser.add_argument("--idioma", default="es-US")
    parser.add_argument("--archivo", default=str(ARCHIVO))
    args = parser.parse_args()

    frases = [
        linea.strip()
        for linea in Path(args.archivo).read_text(encoding="utf-8").splitlines()
        if linea.strip() and not linea.startswith("#")
    ]
    transcribe = boto3.client("transcribe")
    try:
        transcribe.create_vocabulary(VocabularyName=args.nombre, LanguageCode=args.idioma, Phrases=frases)
        print(f"Creando el vocabulario {args.nombre} ({len(frases)} frases)...")
    except ClientError as error:
        if error.response["Error"]["Code"] != "ConflictException":
            raise
        transcribe.update_vocabulary(VocabularyName=args.nombre, LanguageCode=args.idioma, Phrases=frases)
        print(f"Actualizando el vocabulario {args.nombre} ({len(frases)} frases)...")

    while True:
        vocabulario = transcribe.get_vocabulary(VocabularyName=args.nombre)
        estado = vocabulario["VocabularyState"]
        if estado == "READY":
            print("Listo.")
            return
        if estado == "FAILED":
            raise SystemExit(f"Falló: {vocabulario.get('FailureReason')}")
        time.sleep(10)


if __name__ == "__main__":
    main()
