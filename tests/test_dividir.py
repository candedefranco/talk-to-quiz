import pytest

from dividir_bloques import chunk_words


def palabras(n):
    return [str(i) for i in range(n)]


@pytest.mark.parametrize("n, tamanios", [
    (0, []),
    (1500, [1500]),
    (2000, [2000]),
    (2100, [2000, 300]),
    (3800, [2000, 2000]),
    (10000, [2000, 2000, 2000, 2000, 2000, 1000]),
])
def test_tamanio_de_bloques(n, tamanios):
    assert [len(b.split()) for b in chunk_words(palabras(n))] == tamanios


@pytest.mark.parametrize("n", [1, 2000, 2001, 3800, 3801, 10500])
def test_cubre_todas_las_palabras_sin_bloque_repetido(n):
    bloques = chunk_words(palabras(n))
    vistas = {p for b in bloques for p in b.split()}
    assert len(vistas) == n
    assert len(bloques) == len(set(bloques))


def test_solapamiento_entre_bloques():
    a, b = chunk_words(palabras(3000))
    assert a.split()[-200:] == b.split()[:200]
