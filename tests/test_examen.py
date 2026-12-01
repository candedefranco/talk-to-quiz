import generar_examen
from modelos import Pregunta


class BedrockFalso:
    def __init__(self, accion, puntaje):
        self.accion, self.puntaje, self.llamadas = accion, puntaje, []

    def apply_guardrail(self, **kwargs):
        self.llamadas.append(kwargs)
        return {
            "action": self.accion,
            "assessments": [{"contextualGroundingPolicy": {"filters": [{"type": "GROUNDING", "score": self.puntaje}]}}],
        }


def pregunta():
    return Pregunta(
        enunciado="¿Qué hace el post-hook?",
        opciones=["Bloquea comandos", "Corre prettier y eslint", "Abre el navegador", "Define pasos"],
        correcta_idx=1,
        justificacion="Se dispara al guardar y devuelve los errores al agente.",
        bloque_fuente=1,
    )


def test_grounding_usa_el_bloque_fuente(monkeypatch):
    monkeypatch.setenv("GUARDRAIL_ID", "g")
    monkeypatch.setenv("GUARDRAIL_VERSION", "1")
    falso = BedrockFalso("NONE", 0.92)
    monkeypatch.setattr(generar_examen, "bedrock", falso)

    paso, puntaje, caracteres = generar_examen.pregunta_fundamentada(pregunta(), ["bloque cero", "bloque uno"])

    assert paso and puntaje == 0.92 and caracteres > 0
    contenido = falso.llamadas[0]["content"]
    assert contenido[0]["text"] == {"text": "bloque uno", "qualifiers": ["grounding_source"]}
    assert contenido[1]["text"]["qualifiers"] == ["query"]
    assert contenido[2]["text"]["text"].startswith("Corre prettier y eslint")


def test_grounding_descarta_si_interviene(monkeypatch):
    monkeypatch.setenv("GUARDRAIL_ID", "g")
    monkeypatch.setenv("GUARDRAIL_VERSION", "1")
    monkeypatch.setattr(generar_examen, "bedrock", BedrockFalso("GUARDRAIL_INTERVENED", 0.31))

    paso, puntaje, _ = generar_examen.pregunta_fundamentada(pregunta(), ["bloque cero", "bloque uno"])

    assert not paso and puntaje == 0.31


def test_markdown_marca_la_correcta():
    md = generar_examen.a_markdown([pregunta().model_dump()])
    assert "b) Corre prettier y eslint" in md
    assert "*Correcta: b." in md
