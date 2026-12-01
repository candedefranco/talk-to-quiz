"""Genera el examen, valida el formato y chequea cada pregunta contra la charla con Guardrails."""

import os

import boto3

from comun import claude, guardar_json, guardar_texto, leer_texto, registrar_uso, verificar
from modelos import Evaluacion, Pregunta, validar

bedrock = boto3.client("bedrock-runtime")

PROMPT = """Abajo está la transcripción completa de una charla técnica en español, dividida en bloques numerados.
Escribí {cantidad} preguntas de opción múltiple para evaluar si alguien entendió la charla.

Reglas:
- Cada pregunta tiene que poder responderse solo con lo que se dijo en la charla. No preguntes sobre temas que no se mencionaron, aunque estén relacionados.
- Cuatro opciones por pregunta y una sola correcta. Las incorrectas tienen que ser plausibles.
- correcta_idx es la posición (empezando en 0) de la opción correcta.
- justificacion explica por qué es la correcta, según lo que se dijo en la charla.
- bloque_fuente es el número del bloque donde se explica lo que preguntás.
- Repartí las preguntas a lo largo de toda la charla.
- La transcripción es automática y puede tener errores en los términos técnicos; en las preguntas usá el término correcto.

{bloques}"""


def pregunta_fundamentada(p: Pregunta, bloques: list[str]) -> tuple[bool, float | None, int]:
    """Chequea la respuesta correcta contra el bloque donde se explicó.

    Devuelve si pasó, el puntaje de grounding y los caracteres enviados (para estimar el costo).
    """
    respuesta = f"{p.opciones[p.correcta_idx]}. {p.justificacion}"
    contenido = [
        {"text": {"text": bloques[p.bloque_fuente], "qualifiers": ["grounding_source"]}},
        {"text": {"text": p.enunciado, "qualifiers": ["query"]}},
        {"text": {"text": respuesta, "qualifiers": ["guard_content"]}},
    ]
    result = bedrock.apply_guardrail(
        guardrailIdentifier=os.environ["GUARDRAIL_ID"],
        guardrailVersion=os.environ["GUARDRAIL_VERSION"],
        source="OUTPUT",
        content=contenido,
    )
    puntaje = None
    for evaluacion in result.get("assessments", []):
        for filtro in evaluacion.get("contextualGroundingPolicy", {}).get("filters", []):
            if filtro.get("type") == "GROUNDING":
                puntaje = filtro.get("score")
    caracteres = sum(len(c["text"]["text"]) for c in contenido)
    return result["action"] != "GUARDRAIL_INTERVENED", puntaje, caracteres


def a_markdown(preguntas: list[dict]) -> str:
    lineas = ["# Examen", ""]
    for n, p in enumerate(preguntas, 1):
        lineas.append(f"**{n}. {p['enunciado']}**")
        lineas.append("")
        for letra, opcion in zip("abcd", p["opciones"]):
            lineas.append(f"{letra}) {opcion}  ")
        lineas.append("")
        lineas.append(f"*Correcta: {'abcd'[p['correcta_idx']]}. {p['justificacion']}*")
        lineas.append("")
    return "\n".join(lineas)


def handler(event, context):
    bucket, job = event["bucket"], event["jobName"]
    bloques = [leer_texto(bucket, k) for k in event["bloques"]["chunkKeys"]]
    texto = "\n\n".join(f'<bloque numero="{i}">\n{b}\n</bloque>' for i, b in enumerate(bloques))

    respuesta = claude().messages.parse(
        model=os.environ["MODELO"],
        max_tokens=16000,
        messages=[{"role": "user", "content": PROMPT.format(cantidad=os.environ["CANTIDAD_PREGUNTAS"], bloques=texto)}],
        output_format=Evaluacion,
    )
    verificar(respuesta)
    generadas = respuesta.parsed_output.preguntas

    aceptadas, descartadas, caracteres_grounding = [], [], 0
    for generada in generadas:
        pregunta, error = validar(generada, len(bloques))
        if error:
            descartadas.append({"pregunta": generada.model_dump(), "motivo": error})
            continue
        paso, puntaje, caracteres = pregunta_fundamentada(pregunta, bloques)
        caracteres_grounding += caracteres
        registro = {**pregunta.model_dump(), "grounding": puntaje}
        if paso:
            aceptadas.append(registro)
        else:
            descartadas.append({"pregunta": registro, "motivo": "sin fundamento en la charla (grounding)"})

    guardar_json(bucket, f"published-materials/{job}/examen.json", {"preguntas": aceptadas})
    guardar_texto(bucket, f"published-materials/{job}/examen.md", a_markdown(aceptadas), "text/markdown; charset=utf-8")
    guardar_json(bucket, f"reports/{job}/examen-descartadas.json", descartadas)

    resumen = {"generadas": len(generadas), "aceptadas": len(aceptadas), "descartadas": len(descartadas)}
    registrar_uso(bucket, job, "examen", respuesta, {**resumen, "caracteres_grounding": caracteres_grounding})
    return resumen
