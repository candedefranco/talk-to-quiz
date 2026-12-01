"""Esquemas de datos de la extracción y del examen."""

from pydantic import BaseModel, Field, ValidationError, model_validator


class Concepto(BaseModel):
    concepto: str
    explicacion: str
    ejemplo: str = Field(description="El ejemplo concreto que se usó en la charla para explicarlo, o vacío si no hubo")


class PuntosClave(BaseModel):
    conceptos: list[Concepto]


class PreguntaGenerada(BaseModel):
    """Lo que devuelve el modelo. Se valida aparte para poder contar las que llegan mal."""

    enunciado: str
    opciones: list[str]
    correcta_idx: int
    justificacion: str
    bloque_fuente: int


class Evaluacion(BaseModel):
    preguntas: list[PreguntaGenerada]


class Pregunta(BaseModel):
    enunciado: str
    opciones: list[str] = Field(min_length=4, max_length=4)
    correcta_idx: int
    justificacion: str
    bloque_fuente: int  # índice del bloque de la charla donde se explicó

    @model_validator(mode="after")
    def indice_valido(self):
        if not 0 <= self.correcta_idx < len(self.opciones):
            raise ValueError("correcta_idx fuera de rango")
        return self


def validar(generada: PreguntaGenerada, cantidad_bloques: int) -> tuple[Pregunta | None, str | None]:
    """Devuelve la pregunta validada, o el motivo por el que se descarta."""
    try:
        pregunta = Pregunta.model_validate(generada.model_dump())
    except ValidationError as error:
        return None, f"formato: {error.errors()[0]['msg']}"
    if not 0 <= pregunta.bloque_fuente < cantidad_bloques:
        return None, "formato: bloque_fuente fuera de rango"
    return pregunta, None
