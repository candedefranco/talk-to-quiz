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


def test_reparto_proporcional_a_los_conceptos():
    # Los conceptos que extrajo el Map de la charla real, bloque por bloque.
    reparto = generar_examen.repartir(15, [2, 9, 8, 8, 14, 10, 7, 9])
    assert sum(reparto) == 15
    assert reparto == [0, 2, 2, 2, 3, 2, 2, 2]


def test_reparto_sin_conceptos_es_parejo():
    assert generar_examen.repartir(5, [0, 0, 0]) == [2, 2, 1]


def test_cobertura_cuenta_preguntas_por_bloque():
    preguntas = [{"bloque_fuente": 1}, {"bloque_fuente": 1}, {"bloque_fuente": 3}]
    assert generar_examen.cobertura(preguntas, 4) == [0, 2, 0, 1]


class ClaudeFalso:
    """Devuelve siempre la misma pregunta, con un bloque_fuente equivocado a propósito."""

    def __init__(self):
        self.messages, self.pedidos = self, []

    def parse(self, **kwargs):
        from types import SimpleNamespace

        from modelos import Evaluacion, PreguntaGenerada

        self.pedidos.append(kwargs)
        generada = PreguntaGenerada(**{**pregunta().model_dump(), "bloque_fuente": 99})
        return SimpleNamespace(
            parsed_output=Evaluacion(preguntas=[generada]),
            stop_reason="end_turn",
            model="m",
            usage=SimpleNamespace(input_tokens=10, output_tokens=5),
        )


def test_cada_llamada_ve_solo_su_bloque_y_fija_el_bloque_fuente(monkeypatch):
    monkeypatch.setenv("MODELO", "m")
    falso = ClaudeFalso()
    monkeypatch.setattr(generar_examen, "claude", lambda: falso)

    _, generadas = generar_examen.preguntas_de_bloque(3, "texto del bloque tres", 2)

    prompt = falso.pedidos[0]["messages"][0]["content"]
    assert "texto del bloque tres" in prompt and "exactamente 2" in prompt
    assert all(g.bloque_fuente == 3 for g in generadas)


def test_conceptos_nuevos_separa_lo_que_ya_se_vio():
    por_bloque = [
        ["MCP (Model Context Protocol)", "Steering"],
        ["Pre-hook", "Hooks"],
        ["Steering (Dirección)", "Pre hooks", "Memory", "MCP"],
    ]
    nuevos, ya_vistos = generar_examen.conceptos_nuevos(por_bloque)
    assert nuevos == [["MCP (Model Context Protocol)", "Steering"], ["Pre-hook", "Hooks"], ["Memory"]]
    assert ya_vistos == [[], ["MCP (Model Context Protocol)", "Steering"], ["MCP (Model Context Protocol)", "Steering", "Pre-hook", "Hooks"]]


def test_conceptos_con_sigla_y_nombre_son_el_mismo():
    nuevos, _ = generar_examen.conceptos_nuevos([["MCP (Model Context Protocol)"], ["Model Context Protocol (MCP)", "Tool (Herramienta)"], ["Herramientas"]])
    assert nuevos == [["MCP (Model Context Protocol)"], ["Tool (Herramienta)"], []]
