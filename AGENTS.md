# AGENTS.md

- Usar obligatoriamente Conventional Commits escritos en español. Formato: `tipo(alcance opcional): descripción breve en español`; tipos comunes: `feat`, `fix`, `docs`, `chore`, `refactor`, `test`, `perf`, `build` y `ci`.

- Ejecutar desde la raíz: `python bot.py` (o `python3 bot.py` si `python` no apunta a Python 3). Requiere Python 3.10+; el Dockerfile usa Python 3.14.
- Preparar entorno: `python -m venv .venv`, activar el entorno y luego `pip install -r requirements.txt`. En Linux/WSL: `source .venv/bin/activate`.
- Crear `.env` desde `.env.example` y `config.json` desde `config.example.json`; ambos son obligatorios. `.env` debe contener `DISCORD_TOKEN`; `config.json` contiene IDs reales del servidor y no debe publicarse ni reemplazarse con datos de ejemplo.
- `bot.py` resuelve rutas relativas desde la ubicación del script, no desde el directorio de trabajo actual.
- Entrypoint único y arquitectura: todo el comportamiento vive en `bot.py` (configuración, HTTP polling, embeds, vistas persistentes y publicación).
- Antes de ejecutar contra Discord real, revisar `CHANNEL_ID`, `SEDE_CHANNEL_ID`, `RULES_CHANNEL_ID`, `VERIFY_INFO_CHANNEL_ID` y `SEDE_ROLES`: al arrancar el bot actualiza tres canales y puede borrar contenido.
- El arranque ejecuta `poll_loop()` inmediatamente: siempre limpia `CHANNEL_ID` y publica el estado actual del endpoint en la primera iteración, sin importar `SEND_ON_START` (ese campo hoy no se usa).
- En `on_ready`, el bot además limpia y publica las reglas, edita o crea el aviso de verificación, y evita duplicar el selector de sede si encuentra un componente propio reciente.
- El bot requiere permisos de Discord para gestionar mensajes, enviar mensajes, insertar enlaces y leer miembros/canales; además requiere que los IDs apunten a canales de texto válidos.
- Estado de cambios: `STATE_FILE` (por defecto `bot_state.json`, pero `config.json` actual usa `data/bot_state.json`) guarda el hash SHA-256. Su dirección relativa se resuelve desde `bot.py`; borrar el archivo fuerza una publicación inicial.
- `ENDPOINT_URL` debe devolver JSON con `events` como lista (hoy `https://codesunlu.com.ar/api/upcoming-events.json`, generado estáticamente por el repo `Web-CODES`). El bot filtra los eventos con `endDate` anterior a hoy (UTC-3), los ordena por `startDate`, recorta a `ENDPOINT_LIMIT` (1–10) y fuerza HTTP para hosts locales si la URL usa HTTPS.
- Docker: `docker build -t codes-discord-bot . && docker run --rm --env-file .env codes-discord-bot` suele requerir montar/propagar `config.json` si cambia; la imagen copia el `config.json` existente al construir y usa `python bot.py`.
- No hay suite de tests, linter, formateador ni tareas de verificación automatizadas verificadas. La verificación mínima disponible es compilar con `python -m py_compile bot.py` y ejecutar el bot solo con credenciales y IDs seguros de prueba.
