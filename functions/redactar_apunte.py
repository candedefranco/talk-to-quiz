"""Redacta el apunte en Markdown a partir de los conceptos extraídos de cada bloque."""

import json
import os

from comun import claude, guardar_texto, leer_json, registrar_uso, texto_de, verificar

PROMPT = """Abajo están los conceptos que se explicaron en una charla técnica, extraídos bloque por bloque y en orden.
Escribí un apunte en Markdown para que alguien que vino a la charla pueda repasarla.

- Empezá con un título (#) y un párrafo corto que resuma de qué trató la charla.
- Organizalo por temas, en el orden en que se dieron, con subtítulos (##).
- Explicá cada concepto con claridad y mantené el ejemplo que se usó en la charla.
- Los bloques se solapan: si un concepto aparece en dos bloques seguidos, juntalo en uno.
- No agregues información que no esté en los conceptos.
- Escribí en español rioplatense (voseo), en un tono claro y directo.
- Devolvé solo el Markdown del apunte.

<conceptos>
{conceptos}
</conceptos>"""


def handler(event, context):
    bucket, job = event["bucket"], event["jobName"]
    extracciones = [leer_json(bucket, e["extractionKey"]) for e in event["extracciones"]]
    extracciones.sort(key=lambda e: e["indice"])
    conceptos = json.dumps(extracciones, ensure_ascii=False, indent=2)

    respuesta = claude().messages.create(
        model=os.environ["MODELO"],
        max_tokens=16000,
        messages=[{"role": "user", "content": PROMPT.format(conceptos=conceptos)}],
    )
    verificar(respuesta)

    key = f"published-materials/{job}/apunte.md"
    guardar_texto(bucket, key, texto_de(respuesta).strip() + "\n", "text/markdown; charset=utf-8")
    registrar_uso(bucket, job, "apunte", respuesta)
    return {"apunteKey": key}
