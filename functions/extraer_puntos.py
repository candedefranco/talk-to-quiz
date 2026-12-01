"""Extrae los conceptos de un bloque de la charla con un modelo liviano (corre dentro del Map)."""

import os

from comun import claude, guardar_json, leer_texto, registrar_uso, verificar
from modelos import PuntosClave

PROMPT = """Esta es la transcripción de un bloque de una charla técnica en español (bloque {indice}).
Extraé los conceptos que se explican en este bloque. Para cada uno, anotá:
- concepto: el nombre del concepto
- explicacion: qué se dijo sobre él, en dos o tres oraciones, con las palabras de la charla
- ejemplo: el ejemplo concreto que se usó para explicarlo (vacío si no hubo)

No resumas el bloque: extraé conceptos. No agregues nada que no se haya dicho.
La transcripción es automática y puede tener errores en los términos técnicos; corregilos solo si es obvio a qué término se refiere.

<transcripcion>
{texto}
</transcripcion>"""


def handler(event, context):
    bucket, job, indice = event["bucket"], event["jobName"], event["indice"]
    texto = leer_texto(bucket, event["chunkKey"])

    respuesta = claude().messages.parse(
        model=os.environ["MODELO"],
        max_tokens=16000,
        messages=[{"role": "user", "content": PROMPT.format(indice=indice, texto=texto)}],
        output_format=PuntosClave,
    )
    verificar(respuesta)
    puntos = respuesta.parsed_output

    key = f"extractions/{job}/{indice:03}.json"
    guardar_json(bucket, key, {"indice": indice, **puntos.model_dump()})
    registrar_uso(bucket, job, f"extraccion-{indice:03}", respuesta, {"conceptos": len(puntos.conceptos)})
    return {"extractionKey": key, "conceptos": len(puntos.conceptos)}
