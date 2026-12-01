from modelos import PreguntaGenerada, validar


def generada(**cambios):
    base = dict(
        enunciado="¿Qué hace el post-hook?",
        opciones=["a", "b", "c", "d"],
        correcta_idx=1,
        justificacion="Se explicó en la charla.",
        bloque_fuente=2,
    )
    return PreguntaGenerada(**{**base, **cambios})


def test_pregunta_valida():
    pregunta, error = validar(generada(), cantidad_bloques=6)
    assert error is None
    assert pregunta.correcta_idx == 1


def test_descarta_si_no_hay_cuatro_opciones():
    pregunta, error = validar(generada(opciones=["a", "b", "c"]), cantidad_bloques=6)
    assert pregunta is None and error.startswith("formato")


def test_descarta_indice_correcto_fuera_de_rango():
    pregunta, error = validar(generada(correcta_idx=4), cantidad_bloques=6)
    assert pregunta is None and "correcta_idx" in error


def test_descarta_bloque_inexistente():
    pregunta, error = validar(generada(bloque_fuente=6), cantidad_bloques=6)
    assert pregunta is None and "bloque_fuente" in error
