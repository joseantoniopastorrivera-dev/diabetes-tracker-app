"""Implementación del Extractor con Google Gemini (SDK google-genai)."""
import asyncio
import logging

from google import genai
from google.genai import types
from pydantic import ValidationError

from ia.extractor import DatosExtraidos, Entrada, ErrorExtraccion

log = logging.getLogger(__name__)

INSTRUCCIONES = """
Eres un asistente de REGISTRO para una persona con diabetes. Tu única tarea es extraer datos
de su mensaje (texto, nota de voz o captura de pantalla del sensor de glucosa).

Reglas:
- No eres médico. Nunca recomiendes dosis, tratamientos ni des consejos de salud.
- Extrae solo lo que aparece o se dice. Si un dato no está, déjalo en null. No inventes.
- Interpreta expresiones cotidianas: "2 de rápida" -> insulina_rapida 2.0; "me he metido 10 de lenta" -> insulina_basal 10.0.
- Si el mensaje dice cuándo ocurrió ("hace media hora", "anoche a las 11", "esta mañana a las 10") o la captura
  muestra la hora de la lectura, pon esa fecha y hora en fecha_hora_suceso (YYYY-MM-DD HH:MM), calculada a partir
  de la hora del mensaje. Si no se dice, déjalo en null. No escribas horas dentro de comida ni de notas.
- En una captura del sensor, el número grande es la glucosa actual; la gráfica va en tendencia_grafica.
- Si el mensaje tiene varias glucosas, la primera va en glucosa y las demás en otras_glucosas.
- Nunca descartes un número. Si no está claro a qué dato corresponde, ponlo en numeros_sin_identificar:
  no supongas que es insulina ni ningún otro dato.
- Si se te da un REGISTRO ANTERIOR y una CORRECCIÓN, devuelve el registro completo ya corregido:
  conserva lo que la corrección no menciona y cambia o borra lo que sí menciona.
"""


class GeminiExtractor:
    def __init__(self, api_key: str, modelo: str, timeout: float = 20):
        self._cliente = genai.Client(api_key=api_key)
        self._modelo = modelo
        self._timeout = timeout   # segundos: si Google no contesta, la usuaria no se queda esperando
        self._config = types.GenerateContentConfig(
            system_instruction=INSTRUCCIONES,
            response_mime_type="application/json",
            response_schema=DatosExtraidos,   # el modelo está obligado a seguir este esquema
            temperature=0.1,                  # poca creatividad: queremos datos, no prosa
        )

    async def extraer(self, entrada: Entrada) -> DatosExtraidos:
        partes: list = []
        if entrada.imagen:
            partes.append(types.Part.from_bytes(data=entrada.imagen, mime_type="image/jpeg"))
        if entrada.audio:
            partes.append(types.Part.from_bytes(data=entrada.audio, mime_type="audio/ogg"))
        partes.append(construir_prompt(entrada))

        try:
            # client.aio = versión asíncrona: el bot sigue atendiendo mientras Gemini responde
            # wait_for cancela la llamada y lanza TimeoutError si pasa el límite
            respuesta = await asyncio.wait_for(
                self._cliente.aio.models.generate_content(model=self._modelo, contents=partes, config=self._config),
                timeout=self._timeout,
            )
        except Exception as e:  # red, cuota, clave inválida, tiempo agotado... (no se loguea el contenido del mensaje)
            log.error("Error llamando a Gemini: %s", type(e).__name__)
            raise ErrorExtraccion("No se pudo contactar con la IA") from e

        if isinstance(respuesta.parsed, DatosExtraidos):
            return respuesta.parsed
        try:  # por si el SDK no pudo convertirlo: validamos el texto nosotros
            return DatosExtraidos.model_validate_json(respuesta.text or "")
        except ValidationError as e:
            raise ErrorExtraccion("La IA devolvió datos con un formato inesperado") from e


def construir_prompt(entrada: Entrada) -> str:
    """Texto que acompaña a la imagen/audio. Función aparte para poder probarla sin API."""
    lineas = [f"Hora del mensaje: {entrada.momento:%H:%M} del {entrada.momento:%d/%m/%Y} (hora de España)."]
    if entrada.corrige_a is not None:
        lineas.append("REGISTRO ANTERIOR (JSON): " + entrada.corrige_a.model_dump_json(exclude_none=True))
        lineas.append(f"CORRECCIÓN de la usuaria: {entrada.texto}")
    elif entrada.texto:
        lineas.append(f"Mensaje: {entrada.texto}")
    if entrada.audio:
        lineas.append("La usuaria ha enviado una nota de voz: transcríbela mentalmente y extrae los datos.")
    return "\n".join(lineas)
