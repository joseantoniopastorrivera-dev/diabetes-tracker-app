# Informe para retomar la v2 de Federico

Estado del proyecto a **26-11-2026**, para continuar en una conversación nueva sin tener que reconstruir el contexto.

## Cómo usar este informe

Abre una sesión en `C:\dev\diabetes-tracker-app` y empieza con algo así:

> Lee `docs/informe-retomar-v2.md` y seguimos con la v2. Hoy toca [la prueba con la usuaria experta / preparar la fase 2].

Documentos que completan este informe (léelos solo si hacen falta):

| Documento | Qué contiene |
| --- | --- |
| `docs/hoja-de-ruta.md` | Fases 1-4 con su estado (⬜ 🟡 ✅) |
| `docs/decisiones.md` | Decisiones D1-D13 con su motivo |
| `docs/producto.md` | Ficha de producto, Gratis frente a Premium y requisitos de calidad medibles |
| `docs/modelo-de-negocio.md` | Lean Canvas y precios |
| `docs/plan-pruebas-fase1.md` / `.pdf` | Las 21 pruebas de la fase 1 para imprimir |
| `docs/guion-prueba-usuaria.md` / `.pdf` | Guion rápido de la prueba con la usuaria experta |
| `docs/plantilla-plan-pruebas.md` | Plantilla para los planes de pruebas de las fases siguientes |

---

## 1. Dónde estamos

**Fase 1 (Federico sólido): código terminado, pendiente de la prueba real.**

- La rama `v2-fase1` está **fusionada en `main`** desde el 16-11-2026. No le queda ningún commit sin fusionar, así que se puede borrar (en local y en `origin`) cuando se cierre la fase.
- **24 tests en verde** (`.venv/Scripts/python -m pytest`), sin red ni API de pago.
- `main` está sincronizada con GitHub; no hay nada sin push.
- La BD de la v1 tiene copia en `backups/` (ignorada por Git). La migración a la versión 2 del esquema se aplica sola al arrancar el bot.

Qué hace ya la v2:

| Función | Dónde |
| --- | --- |
| Registro por texto, voz y foto del sensor con Gemini (salida estructurada con Pydantic) | `ia/gemini.py` |
| Confirmación obligatoria: ✅ Guardar · ✏️ Corregir · ❌ Descartar | `telegram_bot.py`, `servicios.py` |
| Esquema completo (10 campos y gráfica del sensor) con migración de la v1 | `datos/repositorio.py` |
| `/hoy`, `/semana`, `/deshacer`, `/ayuda`, `/cancelar` | `telegram_bot.py`, `presentacion.py` |
| Lista blanca obligatoria, aviso de IA y aviso legal | `config.py`, `telegram_bot.py` |
| Hora del mensaje convertida a `Europe/Madrid` | `servicios.py` |

Arquitectura por capas: `modelos` → `datos` → `ia` (interfaz `Extractor`) → `servicios` → `telegram_bot` → `bot.py` (raíz de composición). La lógica nunca va en `telegram_bot.py`.

---

## 2. Lo siguiente: cerrar la fase 1

1. **Antes de la prueba:**
   - Añadir `ALLOWED_USER_IDS` al `.env` (tu ID y el de la usuaria experta). Si no sabes el de ella, sale en el log como `Acceso denegado al usuario id=…` la primera vez que escriba.
   - Comprobar que el nombre del modelo (`GEMINI_MODEL`, por defecto `gemini-3.8-flash`) existe en tu cuenta de Gemini. **No se ha probado todavía con la API real.**
   - Imprimir `docs/plan-pruebas-fase1.pdf` y repasar su apartado 3 (preparación).
2. **La prueba:** ronda 1 en una BD de pruebas (`DB_PATH=pruebas_usuaria.db`) y ronda 2 en la BD real. El bot tiene que correr en un ordenador encendido y con internet (polling); lo mejor es tu portátil.
3. **Después:** convertir cada incidencia en una corrección con su test, marcar la fase como ✅ en la hoja de ruta y borrar la rama `v2-fase1`.

---

## 3. Fase 2 (piloto): decisiones abiertas

La lista de funciones está en `docs/hoja-de-ruta.md`. Lo que hay que decidir **antes** de escribir código (la skill `phased-development:prepare-phase` lo plantea como plan por pasos):

| Decisión | Opciones | Mi recomendación |
| --- | --- | --- |
| **Dónde corre el bot** con 5-10 usuarios | Portátil (polling) · VPS en la UE | VPS en la UE (Hetzner u OVH, 5-15 €/mes, según la memoria). Con el portátil, el piloto se cae cada vez que se apaga. |
| **Cómo se da de alta** un usuario del piloto (sustituye a la lista blanca) | Lista blanca ampliada · código de invitación · alta abierta con consentimiento | Código de invitación de un solo uso + consentimiento explícito en el alta. Controla quién entra sin editar el `.env`. |
| **Consentimiento RGPD** | Texto en `/start` · registro del consentimiento en BD | Tabla `consentimientos` (usuario, versión del texto, fecha). Hay que poder demostrarlo. |
| **Informe PDF para el endocrino** | Generarlo en Python · plantilla HTML convertida a PDF | Decidir la librería consultando su documentación actual. El resumen con IA tiene que seguir siendo descriptivo (MDR). |
| **Recordatorios** | `JobQueue` de python-telegram-bot · cron externo | `JobQueue` (requiere el extra `python-telegram-bot[job-queue]`). Se pierden al reiniciar si no se guardan en BD. |
| **Modo cuidador** | Tabla de relaciones usuario-cuidador con permisos de solo lectura | Primero el modelo de datos y las comprobaciones de propiedad (como `obtener_pendiente`), después la interfaz. |
| **Métricas del piloto** | Tabla de eventos · cálculo a partir de `registros` | Tabla de eventos mínima (registro creado, confirmado, corregido), con marcas de tiempo para medir los segundos por registro. |

Cada cambio de esquema va como **migración nueva** al final de `MIGRACIONES`, nunca editando una ya aplicada.

---

## 4. Deuda técnica conocida

Ninguno de estos puntos bloquea la fase 1, pero conviene resolverlos antes o durante el piloto:

1. **SQLite síncrono dentro de handlers async:** cada consulta bloquea el bucle de eventos unos milisegundos. La solución sería `asyncio.to_thread` o `aiosqlite`.
2. **El modo corrección vive en `user_data`, que no persiste.** Si el bot se reinicia a mitad de una corrección, se pierde el modo (no el registro). La solución sería `PicklePersistence`.
3. **Los registros pendientes no caducan**, así que se van acumulando los que nunca se confirman.
4. **Las fechas se guardan como hora local sin zona.** La hora repetida del cambio de horario de octubre es ambigua; a largo plazo habría que guardar UTC (con una migración).
5. **Sin cifrado en reposo** (está planificado para la fase 3, pero en un VPS ya importa).
6. **Los handlers de Telegram** solo tienen test del guardián de la lista blanca; el resto se prueba a mano con el plan de pruebas.

---

## 5. Normas del repo (vigentes a 26-11-2026)

- **Pull requests siempre:** nunca se commitea directo en `main`. Se trabaja con una rama por cambio (nombre con guiones y sin barra), commits pequeños, `gh pr create --fill --base main`, tests y CI en verde, y `gh pr merge <n> --merge --delete-branch`. Commit, push y merge, solo cuando lo pidas.
- **Commits en inglés**, con el formato `type(scope): summary` y un cuerpo que explique el qué y el porqué. Este repo es personal, así que llevan `Co-Authored-By: Claude` (configurado en `.claude/settings.json`). Los commits de la fase 1 están en español con el formato anterior; no se reescriben.
- **No hay CI todavía:** proponer un workflow de GitHub Actions que ejecute pytest antes de la fase 2.
- **Privacidad:** el repo es público. Nunca aparecen el nombre real de la usuaria experta, la BD (`*.db`, `backups/`) ni el `.env`. Se usa el email noreply en los commits.
- **Producto:** nada de dosis, tratamientos ni alertas terapéuticas (MDR, regla 11).
- **Skills de fases:** vienen del plugin `phased-development` (marketplace privado `claude-code-skills-private`): `prepare-phase` para arrancar una fase y `phase-test-plan` para su PDF de pruebas. **Ojo:** `docs/hoja-de-ruta.md` todavía las cita con sus nombres antiguos en español (`preparar-fase`, `plan-pruebas-fase`); hay que actualizarlo.

## 6. Arrancar en local

```bash
python -m venv .venv
.venv/Scripts/python -m pip install -r requirements.txt
.venv/Scripts/python -m pytest
.venv/Scripts/python bot.py
```

El `.env` necesita `TELEGRAM_BOT_TOKEN`, `GEMINI_API_KEY` y `ALLOWED_USER_IDS`. La plantilla es `.env.example`.
