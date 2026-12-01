import re

from iniciar_transcripcion import nombre_de_job


def test_nombre_de_job_valido_para_transcribe():
    nombre = nombre_de_job("raw-events/Equipá a tu agente (29-10).mp4", ahora=0)
    assert re.fullmatch(r"[0-9a-zA-Z._-]+", nombre)
    assert nombre == "Equipa-a-tu-agente-29-10-19700101-000000"


def test_nombre_de_job_sin_caracteres_validos():
    assert nombre_de_job("raw-events/¿¡.mp4", ahora=0) == "charla-19700101-000000"
