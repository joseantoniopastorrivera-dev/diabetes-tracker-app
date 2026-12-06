"""Pruebas de la lectura de la configuración. No leen el .env real: monkeypatch pone las variables."""
import pytest

import config


@pytest.fixture
def entorno(monkeypatch):
    monkeypatch.setattr(config, "load_dotenv", lambda: None)   # que no lea el .env del disco
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "token-falso")
    monkeypatch.setenv("GEMINI_API_KEY", "clave-falsa")
    return monkeypatch


def test_lee_varios_ids(entorno):
    entorno.setenv("ALLOWED_USER_IDS", "123, 456,")
    assert config.cargar_config().usuarios_permitidos == {123, 456}


def test_ids_con_texto_dan_un_mensaje_claro(entorno):
    entorno.setenv("ALLOWED_USER_IDS", "123,@usuaria")
    with pytest.raises(RuntimeError, match="solo puede tener IDs numéricos"):
        config.cargar_config()
