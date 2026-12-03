"""Genera el examen, valida el formato y chequea cada pregunta contra la charla con Guardrails."""

import os
import re
from concurrent.futures import ThreadPoolExecutor

import boto3

from comun import claude, guardar_json, guardar_texto, leer_json, leer_texto, registrar_uso, verificar
from modelos import Evaluacion, Pregunta, validar

bedrock = boto3.client("bedrock-runtime")

PROMPT = """Abajo está el bloque {indice} de la transcripción de una charla técnica en español.
Escribí exactamente {cantidad} preguntas de opción múltiple sobre lo que se explica en este bloque, para evaluar si alguien entendió la charla.

Reglas:
- Cada pregunta tiene que poder responderse solo con lo que se dijo en este bloque. No preguntes sobre temas que no se mencionaron, aunque estén relacionados.
- Cuatro opciones por pregunta y una sola correcta. Las incorrectas tienen que ser plausibles.
- correcta_idx es la posición (empezando en 0) de la opción correcta.
- justificacion explica por qué es la correcta, según lo que se dijo.
- En el enunciado y la justificación hablá de "la charla", nunca del "bloque": quien rinde no sabe que la charla se dividió.
- bloque_fuente es {indice}.
{temas}- La transcripción es automática y puede tener errores en los términos técnicos; en las preguntas usá el término correcto.

<bloque numero="{indice}">
{texto}
</bloque>"""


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


def _claves(concepto: str) -> set[str]:
    """Formas de un concepto para comparar: "MCP (Model Context Protocol)" vale como "mcp"
    y como "model context protocol"; "Pre hooks" y "Pre-hook" son lo mismo."""
    def normal(texto: str) -> str:
        t = " ".join(re.sub(r"[^\wáéíóúñü]+", " ", texto.lower()).split())
        return t[:-1] if t.endswith("s") and len(t) > 3 else t

    partes = [re.sub(r"\(.*?\)", "", concepto)] + re.findall(r"\((.*?)\)", concepto)
    return {normal(p) for p in partes if normal(p)}


def conceptos_nuevos(por_bloque: list[list[str]]) -> tuple[list[list[str]], list[list[str]]]:
    """Para cada bloque, los conceptos que explica por primera vez y los que ya se explicaron antes.

    Al preguntar bloque por bloque, los temas que la charla retoma (por ejemplo en las preguntas
    del público) salían repetidos en el examen.
    """
    vistos: set[str] = set()
    anteriores: list[str] = []
    nuevos, ya_vistos = [], []
    for conceptos in por_bloque:
        nuevos.append([c for c in conceptos if not _claves(c) & vistos])
        ya_vistos.append(list(anteriores))
        for c in conceptos:
            if not _claves(c) & vistos:
                anteriores.append(c)
            vistos |= _claves(c)
    return nuevos, ya_vistos


def repartir(cantidad: int, pesos: list[int]) -> list[int]:
    """Reparte las preguntas entre los bloques en proporción a los conceptos de cada uno.

    Pedirle al modelo que reparta las preguntas no alcanza: en la charla real sacó las 15
    de 3 de los 8 bloques, y con el reparto escrito en el prompt tampoco lo respetó. Por eso
    el reparto lo decide el código y cada bloque se pregunta por separado.
    """
    if not any(pesos):
        pesos = [1] * len(pesos)
    cuotas = [cantidad * p / sum(pesos) for p in pesos]
    reparto = [int(c) for c in cuotas]
    por_resto = sorted(range(len(pesos)), key=lambda i: (-(cuotas[i] - reparto[i]), i))
    for i in por_resto[: cantidad - sum(reparto)]:
        reparto[i] += 1
    return reparto


def cobertura(preguntas: list[dict], cantidad_bloques: int) -> list[int]:
    """Cuántas preguntas quedaron de cada bloque."""
    cuenta = [0] * cantidad_bloques
    for p in preguntas:
        cuenta[p["bloque_fuente"]] += 1
    return cuenta


def guia_de_temas(nuevos: list[str], ya_vistos: list[str]) -> str:
    lineas = []
    if nuevos:
        lineas.append(f"- Preguntá sobre lo que este bloque explica por primera vez: {'; '.join(nuevos)}.")
    if ya_vistos:
        lineas.append(
            f"- Estos temas ya se explicaron antes en la charla; no preguntes sobre ellos aunque se retomen acá, "
            f"tampoco si la transcripción los escribe distinto: {'; '.join(ya_vistos)}."
        )
    return "\n".join(lineas) + "\n" if lineas else ""


def preguntas_de_bloque(indice: int, texto: str, cantidad: int, temas: str = ""):
    """Pide las preguntas de un solo bloque: el modelo no ve el resto de la charla."""
    respuesta = claude().messages.parse(
        model=os.environ["MODELO"],
        max_tokens=16000,
        messages=[{"role": "user", "content": PROMPT.format(indice=indice, cantidad=cantidad, temas=temas, texto=texto)}],
        output_format=Evaluacion,
    )
    verificar(respuesta)
    generadas = respuesta.parsed_output.preguntas
    for g in generadas:
        g.bloque_fuente = indice  # sale de este bloque, diga lo que diga el modelo
    return respuesta, generadas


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

    # Los conceptos que extrajo el Map deciden cuántas preguntas sale de cada bloque (los que se
    # explican por primera vez ahí) y sobre qué preguntar en cada uno.
    cantidad = int(os.environ["CANTIDAD_PREGUNTAS"])
    extracciones = [leer_json(bucket, e["extractionKey"]) for e in event.get("extracciones", [])]
    if len(extracciones) == len(bloques):
        extracciones.sort(key=lambda e: e["indice"])
        nuevos, ya_vistos = conceptos_nuevos([[c["concepto"] for c in e["conceptos"]] for e in extracciones])
    else:
        nuevos, ya_vistos = [[] for _ in bloques], [[] for _ in bloques]
    reparto = repartir(cantidad, [len(n) for n in nuevos])

    pedidos = [(i, bloques[i], n, guia_de_temas(nuevos[i], ya_vistos[i])) for i, n in enumerate(reparto) if n]
    with ThreadPoolExecutor(max_workers=4) as pool:
        resultados = list(pool.map(lambda pedido: preguntas_de_bloque(*pedido), pedidos))
    respuestas = [r for r, _ in resultados]
    generadas = [g for _, gs in resultados for g in gs]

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
    extra = {"caracteres_grounding": caracteres_grounding, "reparto": reparto, "cobertura": cobertura(aceptadas, len(bloques))}
    registrar_uso(bucket, job, "examen", respuestas, {**resumen, **extra, "llamadas": len(respuestas)})
    return resumen
