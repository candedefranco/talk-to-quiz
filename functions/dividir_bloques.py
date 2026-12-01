"""Divide la transcripción en bloques con solapamiento y los guarda en S3.

Por Step Functions viajan solo las keys: cada estado puede pasar como máximo 256 KB.
"""

import os

from comun import guardar_texto, leer_json

TAMANIO = int(os.environ.get("PALABRAS_POR_BLOQUE", "2000"))
SOLAPAMIENTO = int(os.environ.get("PALABRAS_SOLAPAMIENTO", "200"))


def chunk_words(words: list[str], size: int = 2000, overlap: int = 200) -> list[str]:
    chunks, start = [], 0
    while start < len(words):
        end = start + size
        chunks.append(" ".join(words[start:end]))
        if end >= len(words):
            break
        start = end - overlap
    return chunks


def handler(event, context):
    bucket, job = event["bucket"], event["jobName"]
    transcript = leer_json(bucket, event["transcriptKey"])
    words = transcript["results"]["transcripts"][0]["transcript"].split()

    keys = []
    for i, chunk in enumerate(chunk_words(words, TAMANIO, SOLAPAMIENTO)):
        key = f"chunks/{job}/{i:03}.txt"
        guardar_texto(bucket, key, chunk)
        keys.append(key)
    return {"chunkKeys": keys, "palabras": len(words), "bloques": len(keys)}
