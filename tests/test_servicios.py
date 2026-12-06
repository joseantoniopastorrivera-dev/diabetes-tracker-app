"""Pruebas de la lógica con un extractor falso: sin red, sin coste, deterministas."""
from datetime import datetime, timezone

import pytest

from datos.repositorio import Repositorio
from ia.extractor import DatosExtraidos, Entrada
from modelos import Estado
from servicios import ErrorOperacion, ServicioRegistros

USUARIA, OTRA = 1, 2
# 13:30 UTC del 5/11 = 14:30 en Madrid (horario de invierno, UTC+1)
MOMENTO_UTC = datetime(2026, 11, 5, 13, 30, tzinfo=timezone.utc)


class ExtractorFalso:
    """Devuelve siempre lo que le digamos y apunta qué le han pedido."""

    def __init__(self, respuesta: DatosExtraidos):
        self.respuesta = respuesta
        self.recibido: list[Entrada] = []

    async def extraer(self, entrada: Entrada) -> DatosExtraidos:
        self.recibido.append(entrada)
        return self.respuesta


@pytest.fixture
def repo(tmp_path):
    r = Repositorio(str(tmp_path / "prueba.db"))
    r.migrar()
    return r


def servicio(repo, **datos) -> ServicioRegistros:
    return ServicioRegistros(repo, ExtractorFalso(DatosExtraidos(**datos)))


async def test_analizar_guarda_pendiente_en_hora_de_espana(repo):
    s = servicio(repo, glucosa=120, insulina_rapida=4.0)
    r = await s.analizar(USUARIA, "Usuaria", Entrada(momento=MOMENTO_UTC, texto="120 y 4 de rápida"))

    guardado = repo.obtener(r.id)
    assert guardado.estado is Estado.PENDIENTE
    assert guardado.fecha_hora == datetime(2026, 11, 5, 14, 30)
    assert guardado.insulina_rapida == 4.0


async def test_analizar_sin_datos_no_guarda(repo):
    s = servicio(repo)  # la IA no encuentra nada
    r = await s.analizar(USUARIA, None, Entrada(momento=MOMENTO_UTC, texto="hola"))
    assert r.id is None


async def test_confirmar_y_doble_clic(repo):
    s = servicio(repo, glucosa=120)
    r = await s.analizar(USUARIA, None, Entrada(momento=MOMENTO_UTC, texto="120"))

    s.confirmar(USUARIA, r.id)
    assert repo.obtener(r.id).estado is Estado.CONFIRMADO
    with pytest.raises(ErrorOperacion, match="ya está confirmado"):
        s.confirmar(USUARIA, r.id)


async def test_no_se_puede_tocar_un_registro_ajeno(repo):
    s = servicio(repo, glucosa=120)
    r = await s.analizar(USUARIA, None, Entrada(momento=MOMENTO_UTC, texto="120"))
    with pytest.raises(ErrorOperacion):
        s.confirmar(OTRA, r.id)


async def test_corregir_manda_el_registro_anterior_y_guarda_rastro(repo):
    s = servicio(repo, glucosa=120, insulina_rapida=4.0)
    r = await s.analizar(USUARIA, None, Entrada(momento=MOMENTO_UTC, texto="120 y 4 de rápida"))

    s.extractor.respuesta = DatosExtraidos(glucosa=120, insulina_rapida=3.0)
    await s.corregir(USUARIA, r.id, Entrada(momento=MOMENTO_UTC, texto="eran 3"))

    assert s.extractor.recibido[-1].corrige_a.insulina_rapida == 4.0
    corregido = repo.obtener(r.id)
    assert corregido.insulina_rapida == 3.0
    assert corregido.estado is Estado.PENDIENTE          # sigue esperando el ✅
    assert "[corrección] eran 3" in corregido.texto_original


async def test_descartar(repo):
    s = servicio(repo, glucosa=120)
    r = await s.analizar(USUARIA, None, Entrada(momento=MOMENTO_UTC, texto="120"))
    s.descartar(USUARIA, r.id)
    assert repo.obtener(r.id).estado is Estado.DESCARTADO


async def test_deshacer_anula_el_ultimo_confirmado(repo):
    s = servicio(repo, glucosa=120)
    primero = await s.analizar(USUARIA, None, Entrada(momento=MOMENTO_UTC, texto="120"))
    segundo = await s.analizar(USUARIA, None, Entrada(momento=MOMENTO_UTC, texto="120"))
    s.confirmar(USUARIA, primero.id)
    s.confirmar(USUARIA, segundo.id)

    assert s.deshacer(USUARIA).id == segundo.id
    assert repo.obtener(segundo.id).estado is Estado.ANULADO
    assert repo.obtener(primero.id).estado is Estado.CONFIRMADO


def test_deshacer_sin_nada(repo):
    with pytest.raises(ErrorOperacion):
        servicio(repo).deshacer(USUARIA)


async def test_resumen_dia_y_semana_solo_cuentan_confirmados(repo):
    s = servicio(repo, glucosa=60, insulina_rapida=2.0, hidratos_hc=30)
    hoy = await s.analizar(USUARIA, None, Entrada(momento=MOMENTO_UTC, texto="a"))
    s.extractor.respuesta = DatosExtraidos(glucosa=150, insulina_rapida=4.0)
    hace_3_dias = await s.analizar(USUARIA, None, Entrada(momento=datetime(2026, 11, 2, 9, tzinfo=timezone.utc), texto="b"))
    hace_8_dias = await s.analizar(USUARIA, None, Entrada(momento=datetime(2026, 10, 28, 9, tzinfo=timezone.utc), texto="c"))
    sin_confirmar = await s.analizar(USUARIA, None, Entrada(momento=MOMENTO_UTC, texto="d"))
    for r in (hoy, hace_3_dias, hace_8_dias):
        s.confirmar(USUARIA, r.id)

    dia = s.resumen_dia(USUARIA, datetime(2026, 11, 5).date())
    assert [r.id for r in dia.registros] == [hoy.id]
    assert dia.hipoglucemias == 1          # 60 < 70

    semana = s.resumen_semana(USUARIA, datetime(2026, 11, 5).date())
    assert {r.id for r in semana.registros} == {hoy.id, hace_3_dias.id}
    assert semana.total_rapida == 6.0
    assert semana.total_hidratos == 30
    assert semana.media_glucosa == 105
    assert semana.tiempo_en_rango == 50.0  # 150 dentro, 60 fuera
    assert semana.dias_con_registro == 2
    assert sin_confirmar.id not in {r.id for r in semana.registros}


# ---------- Hora del suceso ----------
# MOMENTO_UTC son las 14:30 del 5/11 en Madrid.

async def test_analizar_guarda_la_hora_del_suceso_y_la_del_mensaje(repo):
    s = servicio(repo, glucosa=120, fecha_hora_suceso="2026-11-05 14:00")
    r = await s.analizar(USUARIA, None, Entrada(momento=MOMENTO_UTC, texto="hace media hora tenía 120"))

    guardado = repo.obtener(r.id)
    assert guardado.fecha_hora == datetime(2026, 11, 5, 14, 0)
    assert guardado.fecha_hora_registro == datetime(2026, 11, 5, 14, 30)


@pytest.mark.parametrize("hora_ia, esperada", [
    (None, datetime(2026, 11, 5, 14, 30)),                 # no se dijo: la del mensaje
    ("a las tantas", datetime(2026, 11, 5, 14, 30)),       # ilegible: la del mensaje
    ("2026-11-05 14:33", datetime(2026, 11, 5, 14, 30)),   # relojes desfasados: la del mensaje
    ("2026-11-04 23:00", datetime(2026, 11, 4, 23, 0)),    # "anoche a las 11"
    ("2026-11-05 23:50", datetime(2026, 11, 4, 23, 50)),   # captura posterior al mensaje: de ayer
    ("2026-11-08 10:00", datetime(2026, 11, 5, 14, 30)),   # futuro imposible: la del mensaje
])
async def test_hora_del_suceso_valida_lo_que_da_la_ia(repo, hora_ia, esperada):
    s = servicio(repo, glucosa=120, fecha_hora_suceso=hora_ia)
    r = await s.analizar(USUARIA, None, Entrada(momento=MOMENTO_UTC, texto="120"))
    assert repo.obtener(r.id).fecha_hora == esperada


async def test_corregir_cambia_la_hora_si_la_correccion_la_menciona(repo):
    s = servicio(repo, glucosa=120)
    r = await s.analizar(USUARIA, None, Entrada(momento=MOMENTO_UTC, texto="120"))

    s.extractor.respuesta = DatosExtraidos(glucosa=120, fecha_hora_suceso="2026-11-05 10:00")
    await s.corregir(USUARIA, r.id, Entrada(momento=MOMENTO_UTC, texto="fue a las 10"))

    assert s.extractor.recibido[-1].corrige_a.fecha_hora_suceso == "2026-11-05 14:30"
    corregido = repo.obtener(r.id)
    assert corregido.fecha_hora == datetime(2026, 11, 5, 10, 0)
    assert corregido.fecha_hora_registro == datetime(2026, 11, 5, 14, 30)


async def test_corregir_conserva_la_hora_si_la_ia_no_la_devuelve(repo):
    s = servicio(repo, glucosa=120, fecha_hora_suceso="2026-11-05 10:00")
    r = await s.analizar(USUARIA, None, Entrada(momento=MOMENTO_UTC, texto="a las 10 tenía 120"))

    s.extractor.respuesta = DatosExtraidos(glucosa=130)
    una_hora_despues = datetime(2026, 11, 5, 14, 30, tzinfo=timezone.utc)
    await s.corregir(USUARIA, r.id, Entrada(momento=una_hora_despues, texto="eran 130"))

    assert repo.obtener(r.id).fecha_hora == datetime(2026, 11, 5, 10, 0)


# ---------- Números sueltos y varias glucosas ----------

async def test_un_numero_sin_identificar_se_avisa_sin_adivinar(repo):
    s = servicio(repo, glucosa=140, comida="lentejas", numeros_sin_identificar=[3.0])
    r = await s.analizar(USUARIA, None, Entrada(momento=MOMENTO_UTC, texto="140 3 lentejas"))

    assert r.insulina_rapida is None                       # no supone que el 3 sea insulina
    assert r.avisos == ["no sé qué es: 3. Si es un dato, corrígelo y dime qué es"]


async def test_con_dos_glucosas_guarda_la_primera_y_avisa_de_la_otra(repo):
    s = servicio(repo, glucosa=110, otras_glucosas=[185])
    r = await s.analizar(USUARIA, None, Entrada(momento=MOMENTO_UTC, texto="antes de comer 110 y dos horas después 185"))

    assert repo.obtener(r.id).glucosa == 110
    assert "otra glucosa (185)" in r.avisos[0]


async def test_un_numero_suelto_solo_no_se_guarda_pero_se_avisa(repo):
    s = servicio(repo, numeros_sin_identificar=[3.0])
    r = await s.analizar(USUARIA, None, Entrada(momento=MOMENTO_UTC, texto="3"))

    assert r.id is None
    assert "no sé qué es: 3" in r.avisos[0]


async def test_el_aviso_desaparece_cuando_la_correccion_lo_resuelve(repo):
    s = servicio(repo, glucosa=140, numeros_sin_identificar=[3.0])
    r = await s.analizar(USUARIA, None, Entrada(momento=MOMENTO_UTC, texto="140 3"))

    s.extractor.respuesta = DatosExtraidos(glucosa=140, insulina_rapida=3.0)
    corregido = await s.corregir(USUARIA, r.id, Entrada(momento=MOMENTO_UTC, texto="el 3 es de rápida"))
    assert corregido.avisos == []
    assert repo.obtener(r.id).insulina_rapida == 3.0
