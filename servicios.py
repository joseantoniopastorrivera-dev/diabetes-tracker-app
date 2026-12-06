"""Lógica de Federico. No sabe nada de Telegram: recibe datos y devuelve datos.

Así, la futura API o la app móvil podrán reutilizar exactamente estas reglas.
"""
from datetime import date, datetime, time, timedelta

from config import ZONA_HORARIA
from datos.repositorio import Repositorio
from ia.extractor import DatosExtraidos, Entrada, Extractor, LecturaIA
from modelos import Estado, LecturaTendencia, Registro, Resumen


class ErrorOperacion(Exception):
    """Algo que la usuaria pidió no se puede hacer. El mensaje se le puede mostrar tal cual."""


def a_hora_local(momento: datetime) -> datetime:
    """Pasa una fecha con zona (Telegram la da en UTC) a hora de España sin zona, como se guarda en la BD."""
    return momento.astimezone(ZONA_HORARIA).replace(tzinfo=None)


# Margen para relojes que no coinciden (el del sensor, el del móvil y el de Telegram).
TOLERANCIA = timedelta(minutes=5)


def hora_del_suceso(texto: str | None, momento: datetime) -> datetime | None:
    """Convierte la hora que dio la IA ("YYYY-MM-DD HH:MM") en la hora del suceso.

    `momento` es la hora del mensaje, ya en hora de España. Devuelve None si la IA no
    dio hora o dio una imposible: quien llama decide qué hora usar entonces.
    Una hora posterior al mensaje es del día anterior: una captura de las 23:50 enviada a las 00:10.
    """
    try:
        suceso = datetime.strptime(texto or "", "%Y-%m-%d %H:%M")
    except ValueError:
        return None
    if suceso > momento + TOLERANCIA:
        suceso -= timedelta(days=1)
    if suceso > momento + TOLERANCIA:
        return None                    # ni siquiera ayer tiene sentido: la IA se equivocó
    return min(suceso, momento)        # dentro del margen: la hora del mensaje


def aplicar_datos(registro: Registro, datos: DatosExtraidos) -> None:
    """Copia lo que devolvió la IA al registro (pydantic -> dataclass del dominio)."""
    registro.glucosa = datos.glucosa
    registro.insulina_rapida = datos.insulina_rapida
    registro.insulina_basal = datos.insulina_basal
    registro.hidratos_hc = datos.hidratos_hc
    registro.comida = datos.comida
    registro.ejercicio = datos.ejercicio
    registro.hipoglucemia = datos.hipoglucemia
    registro.sintomas = datos.sintomas
    registro.notas = datos.notas
    registro.tendencia = [LecturaTendencia(l.hora, l.glucosa) for l in (datos.tendencia_grafica or [])]
    registro.avisos = avisos_de_extraccion(datos)


def avisos_de_extraccion(datos: DatosExtraidos) -> list[str]:
    """Avisa de lo que no se apunta, para que nunca se pierda un dato sin que la usuaria lo sepa."""
    avisos = []
    if datos.otras_glucosas:
        glucosas = ", ".join(str(g) for g in datos.otras_glucosas)
        avisos.append(f"he visto otra glucosa ({glucosas}). Solo apunto la primera: mándame la otra aparte, con su hora")
    if datos.numeros_sin_identificar:
        numeros = ", ".join(f"{n:g}".replace(".", ",") for n in datos.numeros_sin_identificar)
        avisos.append(f"no sé qué es: {numeros}. Si es un dato, corrígelo y dime qué es")
    return avisos


def datos_de(registro: Registro) -> DatosExtraidos:
    """Lo contrario de aplicar_datos: para mandar a la IA el registro que se va a corregir."""
    return DatosExtraidos(
        glucosa=registro.glucosa, insulina_rapida=registro.insulina_rapida,
        insulina_basal=registro.insulina_basal, hidratos_hc=registro.hidratos_hc,
        comida=registro.comida, ejercicio=registro.ejercicio, hipoglucemia=registro.hipoglucemia,
        sintomas=registro.sintomas, notas=registro.notas,
        fecha_hora_suceso=f"{registro.fecha_hora:%Y-%m-%d %H:%M}",   # para que la IA la conserve
        tendencia_grafica=[LecturaIA(hora=l.hora, glucosa=l.glucosa) for l in registro.tendencia] or None,
    )


class ServicioRegistros:
    def __init__(self, repo: Repositorio, extractor: Extractor):
        self.repo = repo
        self.extractor = extractor

    async def analizar(self, usuario_id: int, alias: str | None, entrada: Entrada) -> Registro:
        """Extrae los datos y los guarda como PENDIENTES. Si no hay nada útil, no guarda (id = None)."""
        datos = await self.extractor.extraer(entrada)
        momento = a_hora_local(entrada.momento)
        registro = Registro(
            usuario_id=usuario_id, usuario_alias=alias,
            fecha_hora=hora_del_suceso(datos.fecha_hora_suceso, momento) or momento,
            fecha_hora_registro=momento,
            texto_original=entrada.texto or descripcion_adjuntos(entrada),
        )
        aplicar_datos(registro, datos)
        if not registro.esta_vacio():
            self.repo.guardar(registro)
        return registro

    async def corregir(self, usuario_id: int, registro_id: int, entrada: Entrada) -> Registro:
        """Rehace un registro pendiente combinando lo anterior con la corrección."""
        registro = self.obtener_pendiente(usuario_id, registro_id)
        entrada.corrige_a = datos_de(registro)
        datos = await self.extractor.extraer(entrada)
        aplicar_datos(registro, datos)
        # Si la IA no devuelve una hora válida, se queda la que tenía: corregir la dosis no cambia la hora.
        registro.fecha_hora = hora_del_suceso(datos.fecha_hora_suceso, a_hora_local(entrada.momento)) or registro.fecha_hora
        # Guardamos también la corrección: si la IA se equivoca, queda rastro de qué se dijo.
        registro.texto_original += f"\n[corrección] {entrada.texto or descripcion_adjuntos(entrada)}"
        self.repo.actualizar_datos(registro)
        return registro

    def confirmar(self, usuario_id: int, registro_id: int) -> Registro:
        registro = self.obtener_pendiente(usuario_id, registro_id)
        self.repo.cambiar_estado(registro_id, Estado.CONFIRMADO)
        registro.estado = Estado.CONFIRMADO
        return registro

    def descartar(self, usuario_id: int, registro_id: int) -> Registro:
        registro = self.obtener_pendiente(usuario_id, registro_id)
        self.repo.cambiar_estado(registro_id, Estado.DESCARTADO)
        registro.estado = Estado.DESCARTADO
        return registro

    def deshacer(self, usuario_id: int) -> Registro:
        """Anula el último registro confirmado. No lo borra: queda en la BD como ANULADO."""
        registro = self.repo.ultimo(usuario_id, Estado.CONFIRMADO)
        if registro is None:
            raise ErrorOperacion("No hay ningún registro guardado que deshacer.")
        self.repo.cambiar_estado(registro.id, Estado.ANULADO)
        registro.estado = Estado.ANULADO
        return registro

    def resumen_dia(self, usuario_id: int, dia: date) -> Resumen:
        desde = datetime.combine(dia, time.min)
        return self._resumen(usuario_id, desde, desde + timedelta(days=1))

    def resumen_semana(self, usuario_id: int, hoy: date) -> Resumen:
        """Los últimos 7 días, hoy incluido."""
        desde = datetime.combine(hoy - timedelta(days=6), time.min)
        return self._resumen(usuario_id, desde, datetime.combine(hoy + timedelta(days=1), time.min))

    def _resumen(self, usuario_id: int, desde: datetime, hasta: datetime) -> Resumen:
        return Resumen(desde, hasta, self.repo.confirmados_entre(usuario_id, desde, hasta))

    def obtener_pendiente(self, usuario_id: int, registro_id: int) -> Registro:
        """Comprueba que el registro existe, es de esta usuaria y sigue pendiente.

        También evita el doble clic: si ya se confirmó, el segundo intento da error en vez de repetir.
        """
        registro = self.repo.obtener(registro_id)
        if registro is None or registro.usuario_id != usuario_id:
            raise ErrorOperacion("No encuentro ese registro.")
        if registro.estado is not Estado.PENDIENTE:
            raise ErrorOperacion(f"Ese registro ya está {registro.estado.value}.")
        return registro


def descripcion_adjuntos(entrada: Entrada) -> str:
    partes = [nombre for nombre, hay in (("[foto]", entrada.imagen), ("[nota de voz]", entrada.audio)) if hay]
    return " ".join(partes) or "[mensaje vacío]"
