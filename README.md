# CODES Discord Bot (Python)

Bot de Discord que consulta un endpoint de eventos cada 12 horas (configurable), detecta cambios y cuando hay actualizacion:

- Borra todos los mensajes del canal configurado.
- Publica un embed con color, logo y miniatura configurables.

## Requisitos

- Python 3.10+
- Un bot de Discord agregado a tu servidor con permisos:
  - Ver canal
  - Leer historial de mensajes
  - Administrar mensajes
  - Enviar mensajes
  - Insertar enlaces

## Instalacion

```bash
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
```

## Configuracion

1. Copiar `.env.example` a `.env`
2. Completar en el archivo `.env` el token del bot:
   - `DISCORD_TOKEN`: token del bot.
3. Copiar `config.example.json` a `config.json`
4. Configurar las opciones en `config.json`. Algunas variables importantes:
   - `CHANNEL_ID`: id del canal de texto donde se publicara.
   - `WELCOME_CHANNEL_ID`: id del canal de texto donde se enviarán las bienvenidas (vacío para desactivarlas).
   - `ENDPOINT_URL`: URL del endpoint GET (`https://codesunlu.com.ar/api/upcoming-events.json`).
   - `ENDPOINT_LIMIT`: cuántos eventos mostrar (`1` a `10`, default `5`).
   - `POLL_INTERVAL_HOURS`: cada cuantas horas consultar (default `12`).

Comportamiento de publicacion:

- Al iniciar, el bot siempre borra el canal configurado y publica el estado actual del endpoint.
- Luego, vuelve a publicar solo cuando detecta cambios en el endpoint.

Si el endpoint corre en local (por ejemplo `localhost:5173`), usa `http://` y no `https://` para evitar errores SSL como `WRONG_VERSION_NUMBER`.

## Ejecutar

```bash
python bot.py
```

## Como detecta cambios

- El bot guarda en `STATE_FILE` (default `bot_state.json`) un hash SHA-256 de los eventos que publicaría (no de la respuesta entera, para que `generatedAt` no fuerce republicar en cada deploy).
- Así también republica cuando un evento termina o pasa a estar en curso, aunque el JSON no cambie.
- Si el hash cambia respecto del ultimo guardado, considera que hubo actualizacion y publica nuevamente.

## Nota sobre el endpoint

El endpoint lo genera la web (repo `Web-CODES`, archivo `src/pages/api/upcoming-events.json.ts`) en cada deploy a GitHub Pages. Es un JSON estático, así que:

- No acepta parámetros: el bot filtra por fecha (hora de Argentina) y recorta a `ENDPOINT_LIMIT` por su cuenta.
- Puede traer eventos que ya terminaron si la web no se volvió a publicar; el bot los descarta usando `endDate`.

Formato de la respuesta:

```json
{
  "generatedAt": "2026-11-28T04:25:39.244Z",
  "timezone": "America/Argentina/Buenos_Aires",
  "calendarYear": 2026,
  "calendarUrl": "https://codesunlu.com.ar/calendario",
  "count": 9,
  "events": [
    {
      "id": "inscripcion-finales-diciembre-2026",
      "title": "Inscripción a exámenes finales de Diciembre",
      "description": "Período de inscripción por sistema académico...",
      "date": "2026-12-07",
      "startDate": "2026-12-07",
      "endDate": "2026-12-21",
      "dateDisplay": "7 al 21 de diciembre de 2026",
      "category": "Exámenes Finales",
      "period": "Cierre de Año",
      "isConfirmed": true,
      "url": "https://codesunlu.com.ar/calendario#inscripcion-finales-diciembre-2026"
    }
  ]
}
```

`date` se mantiene por compatibilidad con el formato anterior (`title`, `description`, `date`).
