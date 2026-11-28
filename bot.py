import asyncio
import contextlib
import hashlib
import json
import logging
import os
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit, urlunsplit

import aiohttp
import discord
from dotenv import load_dotenv


load_dotenv()
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)s | %(name)s | %(message)s",
)
logger = logging.getLogger("codes-discord-bot")

BASE_DIR = Path(__file__).parent.resolve()

# Argentina no usa horario de verano: UTC-3 fijo evita depender de tzdata en la imagen.
ARGENTINA_TZ = timezone(timedelta(hours=-3))

# Discord corta la descripción de un embed en 4096 caracteres.
EMBED_DESCRIPTION_LIMIT = 4096
MAX_EVENTS_IN_EMBED = 10
BRAND_COLOR = discord.Color(0x39C0C3)
BRAND_FOOTER = "Centro Organizado de Estudiantes de Sistemas • UNLu"
BRAND_LOGO_URL = (
    "https://raw.githubusercontent.com/CODES-UNLU/Identidad-CODES/main/"
    "png/logo-oscuro-1024.png"
)


def resolve_path(p: Path | str) -> Path:
    path = Path(p)
    if path.is_absolute():
        return path
    if path.exists():
        return path
    return BASE_DIR / path


# ---------------------------------------------------------------------------
# Config
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class Config:
    discord_token: str
    channel_id: int
    sede_channel_id: int
    rules_channel_id: int
    verify_info_channel_id: int
    welcome_channel_id: int | None
    student_role_id: int
    sede_roles: dict[str, int]
    endpoint_url: str
    endpoint_limit: int
    request_timeout_seconds: int
    poll_interval_hours: float
    send_on_start: bool
    state_file: Path


    @staticmethod
    def load() -> "Config":
        token = os.getenv("DISCORD_TOKEN", "").strip()
        if not token:
            raise ValueError("Falta DISCORD_TOKEN en variables de entorno (o archivo .env)")

        config_path = resolve_path("config.json")
        if not config_path.exists():
            raise FileNotFoundError("Falta config.json. Copia config.example.json a config.json y completalo.")

        with open(config_path, "r", encoding="utf-8") as f:
            data = json.load(f)

        channel_raw = str(data.get("CHANNEL_ID", "")).strip()
        sede_channel_raw = str(data.get("SEDE_CHANNEL_ID", "")).strip()
        rules_channel_raw = str(data.get("RULES_CHANNEL_ID", "")).strip()
        verify_info_raw = str(data.get("VERIFY_INFO_CHANNEL_ID", "")).strip()
        welcome_channel_raw = str(data.get("WELCOME_CHANNEL_ID", "")).strip()
        student_role_raw = str(data.get("STUDENT_ROLE_ID", "")).strip()
        endpoint_url = str(data.get("ENDPOINT_URL", "")).strip()

        if not channel_raw.isdigit():
            raise ValueError("CHANNEL_ID en config.json debe ser un numero valido")
        if not sede_channel_raw.isdigit():
            raise ValueError("SEDE_CHANNEL_ID en config.json debe ser un numero valido")
        if not rules_channel_raw.isdigit():
            raise ValueError("RULES_CHANNEL_ID en config.json debe ser un numero valido")
        if not verify_info_raw.isdigit():
            raise ValueError("VERIFY_INFO_CHANNEL_ID en config.json debe ser un numero valido")
        if welcome_channel_raw and not welcome_channel_raw.isdigit():
            raise ValueError("WELCOME_CHANNEL_ID en config.json debe ser un numero valido")
        if not student_role_raw.isdigit():
            raise ValueError("STUDENT_ROLE_ID en config.json debe ser un numero valido")
        if not endpoint_url:
            raise ValueError("Falta ENDPOINT_URL en config.json")

        raw_roles = data.get("SEDE_ROLES", {})
        sede_roles = {name: int(role_id) for name, role_id in raw_roles.items()}

        return Config(
            discord_token=token,
            channel_id=int(channel_raw),
            sede_channel_id=int(sede_channel_raw),
            rules_channel_id=int(rules_channel_raw),
            verify_info_channel_id=int(verify_info_raw),
            welcome_channel_id=int(welcome_channel_raw) if welcome_channel_raw else None,
            student_role_id=int(student_role_raw),
            sede_roles=sede_roles,
            endpoint_url=endpoint_url,
            endpoint_limit=max(1, min(int(data.get("ENDPOINT_LIMIT", 5)), MAX_EVENTS_IN_EMBED)),
            request_timeout_seconds=max(5, int(data.get("REQUEST_TIMEOUT_SECONDS", 20))),
            poll_interval_hours=max(0.1, float(data.get("POLL_INTERVAL_HOURS", 12.0))),
            send_on_start=bool(data.get("SEND_ON_START", False)),
            state_file=resolve_path(data.get("STATE_FILE", "bot_state.json")),
        )


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def apply_brand(embed: discord.Embed) -> discord.Embed:
    """Aplica el color, logo y pie oficiales del CODES a todos los embeds."""
    embed.color = BRAND_COLOR
    embed.set_thumbnail(url=BRAND_LOGO_URL)
    embed.set_footer(text=BRAND_FOOTER)
    return embed


def stable_hash(payload: dict[str, Any]) -> str:
    serialized = json.dumps(payload, sort_keys=True, ensure_ascii=True, separators=(",", ":"))
    return hashlib.sha256(serialized.encode("utf-8")).hexdigest()


def load_saved_hash(state_file: Path) -> str | None:
    if not state_file.exists():
        return None

    try:
        raw = json.loads(state_file.read_text(encoding="utf-8"))
        current_hash = raw.get("hash")
        return current_hash if isinstance(current_hash, str) else None
    except (json.JSONDecodeError, OSError):
        logger.warning("No se pudo leer el archivo de estado. Se vuelve a generar.")
        return None


def save_hash(state_file: Path, new_hash: str) -> None:
    state_file.parent.mkdir(parents=True, exist_ok=True)
    state_file.write_text(json.dumps({"hash": new_hash}, ensure_ascii=True), encoding="utf-8")


def truncate(value: str, limit: int) -> str:
    if len(value) <= limit:
        return value
    return value[: limit - 1] + "…"


def format_event_date(value: Any) -> str:
    date_raw = str(value or "-").strip()
    if not date_raw or date_raw == "-":
        return "-"

    try:
        return datetime.strptime(date_raw, "%Y-%m-%d").strftime("%d/%m/%Y")
    except ValueError:
        return date_raw


def today_iso() -> str:
    """Fecha de hoy en Argentina como YYYY-MM-DD."""
    return datetime.now(ARGENTINA_TZ).strftime("%Y-%m-%d")


def event_start(event: dict[str, Any]) -> str:
    return str(event.get("startDate") or event.get("date") or "").strip()


def event_end(event: dict[str, Any]) -> str:
    return str(event.get("endDate") or event_start(event)).strip()


def select_upcoming_events(payload: dict[str, Any], today: str, limit: int) -> list[dict[str, Any]]:
    """Devuelve los eventos que no terminaron, ordenados por fecha de inicio.

    El endpoint de la web es un JSON estático generado en cada deploy, así que
    puede traer eventos que ya pasaron y no respeta `?limit=`: el filtro por
    fecha y el recorte se hacen acá.
    """
    events = payload.get("events", [])
    if not isinstance(events, list):
        return []

    upcoming = [
        event for event in events
        if isinstance(event, dict) and (not event_end(event) or event_end(event) >= today)
    ]
    upcoming.sort(key=lambda event: (event_start(event), event_end(event)))
    return upcoming[:limit]


def format_event_when(event: dict[str, Any]) -> str:
    display = str(event.get("dateDisplay") or "").strip()
    if display:
        return display

    start, end = event_start(event), event_end(event)
    if not start:
        return "-"
    if end and end != start:
        return f"{format_event_date(start)} al {format_event_date(end)}"
    return format_event_date(start)


def is_event_in_progress(event: dict[str, Any], today: str) -> bool:
    start, end = event_start(event), event_end(event)
    return bool(start) and start <= today <= end


# ---------------------------------------------------------------------------
# Embed builders
# ---------------------------------------------------------------------------

def build_events_embed(
    config: Config,
    events: list[dict[str, Any]],
    today: str,
    calendar_url: str | None = None,
) -> discord.Embed:
    embed = discord.Embed(
        title="📅  Próximos eventos universitarios y del CODES",
        url=calendar_url or None,
    )

    footer_lines: list[str] = []
    if calendar_url:
        footer_lines = [f"🔗  [Ver el calendario completo]({calendar_url})"]

    if not events:
        embed.description = "\n".join(["> *No hay eventos próximos.*", "", *footer_lines])
        return apply_brand(embed)

    lines: list[str] = []
    reserved = len("\n".join(footer_lines)) + 1

    for idx, event in enumerate(events[:MAX_EVENTS_IN_EMBED], start=1):
        title = truncate(str(event.get("title") or "Sin título"), 80)
        description = truncate(str(event.get("description") or "").strip(), 300)
        category = str(event.get("category") or "").strip()
        when = format_event_when(event)

        block = [f"### {idx}.  {title}"]

        if when and when != "-":
            status = "  ·  🟦 **En curso**" if is_event_in_progress(event, today) else ""
            block.append(f"> 🗓️  `{when}`{status}")

        if category:
            block.append(f"> 🏷️  {category}")

        if description and description.lower() not in {"sin descripción", "sin descripcion"}:
            block.append(f"> {description}")

        block.append("")

        if len("\n".join(lines + block)) + reserved > EMBED_DESCRIPTION_LIMIT:
            break
        lines.extend(block)

    embed.description = "\n".join(lines + footer_lines)

    return apply_brand(embed)


def build_sede_embed(config: Config) -> discord.Embed:
    embed = discord.Embed(
        title="📍  Seleccioná tu Sede / Centro Regional",
    )

    lines = [
        "Elegí tu sede de cursada en el menú desplegable de abajo.",
        "Al seleccionar una sede se te asignará el rol correspondiente.",
        "",
        "> ⚠️ *Solo podés tener **una sede** asignada a la vez.*",
        "> *Si elegís otra, la anterior se reemplaza automáticamente.*",
        "",
        "### Sedes disponibles",
    ]

    for name in config.sede_roles:
        lines.append(f"  •  {name}")

    embed.description = "\n".join(lines)
    return apply_brand(embed)


def build_rules_embed(config: Config) -> discord.Embed:
    embed = discord.Embed(
        title="📜  Normas de la Comunidad — CODES",
    )

    lines = [
        "Para mantener un ambiente de aprendizaje y colaboración sano, todos los",
        "miembros de la **Licenciatura en Sistemas** debemos seguir estas pautas:",
        "",
        "### 1️⃣  Respeto y Cordialidad",
        "> Trata a tus compañeros y docentes con respeto. No se tolerará el acoso, la",
        "> discriminación ni los insultos de ningún tipo.",
        "",
        "### 2️⃣  Canales Temáticos",
        "> Utiliza los canales correspondientes para cada tema.",
        "",
        "### 3️⃣  Contenido Académico",
        "> Ayuda a otros, pero evita fomentar el plagio. Compartir material de estudio es",
        "> bienvenido, pero las resoluciones de exámenes en vivo están prohibidas.",
        "",
        "### 4️⃣  Spam y Publicidad",
        "> Prohibido el spam de otros servidores, productos o servicios sin autorización",
        "> previa del CODES.",
        "",
        "### 5️⃣  Identidad Real",
        "> Se recomienda usar tu **nombre real** para facilitar la comunicación",
        "> académica, pero hacerlo es solo una sugerencia.",
        "> El servidor cuenta con mecanismos de seguridad para actuar si alguien hace un mal uso de la comunidad. 🔥",
        "",
        "*El desconocimiento de estas reglas no exime de su cumplimiento.*",
    ]

    embed.description = "\n".join(lines)
    return apply_brand(embed)


def build_verification_info_embed(config: Config) -> discord.Embed:
    embed = discord.Embed(
        title="🛡️  Información de ingreso — CODES",
    )

    embed.description = "\n".join([
        "Para ingresar al servidor, seguí las instrucciones del bot **Double Counter**",
        "y completá la verificación por IP. Esto ayuda a mantener segura la comunidad.",
        "",
        "### 🏫  Elegir tu sede",
        "> Después de verificarte, andá al canal de sedes y elegí tu sede de cursada",
        "> en el menú desplegable. Solo podés tener una sede asignada a la vez.",
        "",
        "### 🪪  Nombre en Discord",
        "> Se recomienda colocar tu **nombre real** para facilitar la comunicación,",
        "> pero es solo una sugerencia. La verificación por IP ayuda a mantener",
        "> segura la comunidad si alguien hace un mal uso del servidor. 🔥",
    ])
    return apply_brand(embed)


def build_welcome_embed(config: Config, member: discord.Member) -> discord.Embed:
    embed = discord.Embed(
        title="🎓 Bienvenido/a a CODES",
        description=(
            f"¡Hola {member.mention}! 👋\n"
            "Bienvenido/a al servidor oficial del **Centro Organizado de Estudiantes "
            "de Sistemas de la UNLu (CODES)**.\n"
            "Este es tu espacio para informarte, participar y crecer junto a la comunidad."
        ),
    )
    embed.add_field(
        name="📌 ¿Qué encontrarás aquí?",
        value="Noticias académicas, eventos, oportunidades laborales, ayuda en materias y un lugar para compartir con tus compañeros.",
        inline=False,
    )
    embed.add_field(
        name="📖 Normas básicas",
        value=(
            "Respeto, colaboración y participación activa.\n"
            f"*(Lee el canal <#{config.rules_channel_id}> para más detalles).*"
        ),
        inline=False,
    )
    embed.add_field(
        name="✅ ¿Cómo empezar?",
        value=(
            f"1. Dirígete al canal <#{config.rules_channel_id}> y presiona el botón ✅ para aceptar las normas.\n"
            f"2. Luego ve al canal <#{config.sede_channel_id}> y selecciona tu sede.\n"
            "3. ¡Listo! Ya podrás acceder a todos los canales del servidor."
        ),
        inline=False,
    )
    return apply_brand(embed)


# ---------------------------------------------------------------------------
# Sede: Select + View
# ---------------------------------------------------------------------------

class SedeSelect(discord.ui.Select):
    def __init__(self, config: Config):
        self.config = config
        self.sede_roles = config.sede_roles
        options = [
            discord.SelectOption(label=name, value=str(role_id))
            for name, role_id in config.sede_roles.items()
        ]
        super().__init__(
            custom_id="sede_selector",
            placeholder="Elegí tu sede...",
            min_values=1,
            max_values=1,
            options=options,
        )

    async def callback(self, interaction: discord.Interaction) -> None:
        member = interaction.user
        if not isinstance(member, discord.Member):
            await interaction.response.send_message(
                "No se pudo determinar tu usuario.", ephemeral=True
            )
            return

        selected_role_id = int(self.values[0])
        guild = interaction.guild
        if guild is None:
            await interaction.response.send_message(
                "Este comando solo funciona en un servidor.", ephemeral=True
            )
            return

        all_sede_role_ids = set(self.sede_roles.values())

        # Quitar todos los roles de sede que tenga actualmente
        roles_to_remove = [
            role for role in member.roles
            if role.id in all_sede_role_ids and role.id != selected_role_id
        ]
        for role in roles_to_remove:
            try:
                await member.remove_roles(role, reason="Cambio de sede")
            except discord.HTTPException as exc:
                logger.warning("No se pudo quitar rol %s a %s: %s", role.name, member, exc)

        # Asignar el nuevo rol de sede
        new_role = guild.get_role(selected_role_id)
        if new_role is None:
            await interaction.response.send_message(
                "No se encontró el rol de esa sede.", ephemeral=True
            )
            return

        # Verificar si ya tiene el rol seleccionado
        if new_role in member.roles:
            await interaction.response.send_message(
                f"Ya tenés la sede **{new_role.name}** asignada. ✅",
                ephemeral=True,
            )
            return

        try:
            await member.add_roles(new_role, reason="Selección de sede")
        except discord.HTTPException as exc:
            logger.warning("No se pudo asignar rol %s a %s: %s", new_role.name, member, exc)
            await interaction.response.send_message(
                "Hubo un error al asignarte la sede. Intentá de nuevo.", ephemeral=True
            )
            return

        sede_name = next(
            (name for name, rid in self.sede_roles.items() if rid == selected_role_id),
            new_role.name,
        )
        await interaction.response.send_message(
            f"¡Listo! Tu sede fue cambiada a **{sede_name}**. 🏫",
            ephemeral=True,
        )


class SedeSelectView(discord.ui.View):
    def __init__(self, config: Config):
        super().__init__(timeout=None)
        self.add_item(SedeSelect(config))


# ---------------------------------------------------------------------------
# Utilities
# ---------------------------------------------------------------------------

async def clear_channel(channel: discord.TextChannel) -> None:
    messages = [message async for message in channel.history(limit=None)]
    if not messages:
        return

    for message in messages:
        try:
            await message.delete()
        except discord.HTTPException as exc:
            logger.warning("No se pudo borrar mensaje %s: %s", message.id, exc)


# ---------------------------------------------------------------------------
# Bot
# ---------------------------------------------------------------------------

class CalendarWatcherBot(discord.Client):
    def __init__(self, config: Config):
        # El bot no usa canales de voz: se instala discord.py sin el extra `voice`
        # (PyNaCl y davey), así que se silencian los avisos de voz no soportada.
        discord.VoiceClient.warn_nacl = False
        discord.VoiceClient.warn_dave = False

        intents = discord.Intents.default()
        intents.guilds = True
        intents.messages = True
        intents.members = True
        super().__init__(intents=intents)

        self.config = config
        self.tree = discord.app_commands.CommandTree(self)
        self.session: aiohttp.ClientSession | None = None
        self.poll_task: asyncio.Task | None = None

    async def setup_hook(self) -> None:
        # Registrar la vista persistente de selección de sede.
        self.add_view(SedeSelectView(self.config))

        # Sincronizar comandos slash (limpia comandos obsoletos en Discord)
        try:
            await self.tree.sync()
            logger.info("Comandos Slash sincronizados correctamente.")
        except Exception as exc:
            logger.exception("Error al sincronizar comandos Slash: %s", exc)

        timeout = aiohttp.ClientTimeout(total=self.config.request_timeout_seconds)
        self.session = aiohttp.ClientSession(timeout=timeout)
        self.poll_task = asyncio.create_task(self.poll_loop())

    async def close(self) -> None:
        if self.poll_task:
            self.poll_task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self.poll_task
        if self.session and not self.session.closed:
            await self.session.close()
        await super().close()

    async def on_ready(self) -> None:
        logger.info("Bot conectado como %s", self.user)
        await self.post_verification_info()
        await self.post_rules_embed()
        await self.post_sede_selector()

    async def on_member_join(self, member: discord.Member) -> None:
        """Publica el embed de bienvenida cuando se une una persona."""
        channel_id = self.config.welcome_channel_id
        if channel_id is None:
            logger.warning("WELCOME_CHANNEL_ID no está configurado; se omite la bienvenida.")
            return

        channel = self.get_channel(channel_id)
        if channel is None:
            try:
                channel = await self.fetch_channel(channel_id)
            except discord.HTTPException:
                logger.exception("No se pudo acceder al canal de bienvenida (WELCOME_CHANNEL_ID).")
                return

        if not isinstance(channel, discord.TextChannel):
            logger.error("WELCOME_CHANNEL_ID no corresponde a un canal de texto.")
            return
        if channel.guild.id != member.guild.id:
            logger.error("El miembro ingresó a otro servidor distinto al canal de bienvenida configurado.")
            return

        await channel.send(embed=build_welcome_embed(self.config, member))
        logger.info("Mensaje de bienvenida publicado para %s (%s).", member, member.id)

    # -- Endpoint URL builder --

    def build_endpoint_url(self) -> str:
        parts = urlsplit(self.config.endpoint_url)

        hostname = (parts.hostname or "").lower()
        is_local_host = hostname in {"localhost", "127.0.0.1", "::1"}
        scheme = parts.scheme.lower()

        # En desarrollo local, muchos servidores (ej. Vite) exponen HTTP sin TLS.
        if is_local_host and scheme == "https":
            logger.warning(
                "ENDPOINT_URL usa https en host local (%s). Se fuerza http para evitar error SSL.",
                hostname,
            )
            parts = parts._replace(scheme="http")

        return urlunsplit(parts)

    async def fetch_calendar_payload(self) -> dict[str, Any]:
        if not self.session:
            raise RuntimeError("Sesion HTTP no inicializada")

        url = self.build_endpoint_url()

        async with self.session.get(url) as response:
            response.raise_for_status()
            # content_type=None: acepta el JSON aunque el servidor no mande application/json.
            payload = await response.json(content_type=None)
            if not isinstance(payload, dict):
                raise ValueError("Respuesta del endpoint invalida")
            return payload

    # -- Post updates --

    async def post_update(
        self,
        events: list[dict[str, Any]],
        today: str,
        calendar_url: str | None,
    ) -> None:
        channel = self.get_channel(self.config.channel_id)
        if channel is None:
            channel = await self.fetch_channel(self.config.channel_id)

        if not isinstance(channel, discord.TextChannel):
            raise ValueError("El CHANNEL_ID no corresponde a un canal de texto")

        await clear_channel(channel)

        embed = build_events_embed(self.config, events, today, calendar_url)
        await channel.send(embed=embed)

    # -- Verification info embed --

    async def post_verification_info(self) -> None:
        """Edita el mensaje informativo existente o lo publica si falta."""
        channel = self.get_channel(self.config.verify_info_channel_id)
        if channel is None:
            try:
                channel = await self.fetch_channel(self.config.verify_info_channel_id)
            except discord.HTTPException:
                logger.error("No se pudo acceder al canal de verificación (VERIFY_INFO_CHANNEL_ID).")
                return

        if not isinstance(channel, discord.TextChannel):
            logger.error("VERIFY_INFO_CHANNEL_ID no corresponde a un canal de texto.")
            return

        embed = build_verification_info_embed(self.config)
        async for message in channel.history(limit=50, oldest_first=True):
            if message.author == self.user and message.embeds:
                await message.edit(embed=embed)
                logger.info("Texto de verificación actualizado mediante edición.")
                return

        await channel.send(embed=embed)
        logger.info("Texto de verificación publicado porque no existía.")

    # -- Rules embed --

    async def post_rules_embed(self) -> None:
        """Limpia el canal de reglas y publica las normas sin componentes."""
        channel = self.get_channel(self.config.rules_channel_id)
        if channel is None:
            try:
                channel = await self.fetch_channel(self.config.rules_channel_id)
            except discord.HTTPException:
                logger.error("No se pudo acceder al canal de reglas (RULES_CHANNEL_ID).")
                return

        if not isinstance(channel, discord.TextChannel):
            logger.error("RULES_CHANNEL_ID no corresponde a un canal de texto.")
            return

        await clear_channel(channel)
        embed = build_rules_embed(self.config)
        await channel.send(embed=embed)
        logger.info("Embed de reglas publicado.")

    # -- Sede selector --

    async def post_sede_selector(self) -> None:
        """Publica (o re-publica) el embed de selección de sede con dropdown."""
        channel = self.get_channel(self.config.sede_channel_id)
        if channel is None:
            try:
                channel = await self.fetch_channel(self.config.sede_channel_id)
            except discord.HTTPException:
                logger.error("No se pudo acceder al canal de sedes (SEDE_CHANNEL_ID).")
                return

        if not isinstance(channel, discord.TextChannel):
            logger.error("SEDE_CHANNEL_ID no corresponde a un canal de texto.")
            return

        # Verificar si ya existe un mensaje con el dropdown para no duplicar
        async for message in channel.history(limit=10):
            if message.author == self.user and message.components:
                logger.info("El embed de sedes ya existe en el canal. No se re-publica.")
                return

        await clear_channel(channel)
        embed = build_sede_embed(self.config)
        view = SedeSelectView(self.config)
        await channel.send(embed=embed, view=view)
        logger.info("Embed de selección de sede publicado.")

    # -- Polling loop --

    async def poll_loop(self) -> None:
        state_file = self.config.state_file
        saved_hash = load_saved_hash(state_file)
        first_iteration = True

        await self.wait_until_ready()

        while not self.is_closed():
            try:
                payload = await self.fetch_calendar_payload()
                today = today_iso()
                events = select_upcoming_events(payload, today, self.config.endpoint_limit)
                calendar_url = str(payload.get("calendarUrl") or "").strip() or None

                # Se hashea solo lo que se publica (no `generatedAt`): así cada deploy de la
                # web no fuerza una republicación, pero sí cuando un evento termina o empieza.
                current_hash = stable_hash({
                    "events": events,
                    "in_progress": [is_event_in_progress(event, today) for event in events],
                    "calendar_url": calendar_url,
                })

                has_changed = saved_hash is not None and current_hash != saved_hash
                should_post_initial = first_iteration

                if should_post_initial:
                    logger.info("Arranque detectado. Se limpia canal y se publica estado actual.")
                    await self.post_update(events, today, calendar_url)
                elif has_changed:
                    logger.info("Cambio detectado. Se actualiza canal.")
                    await self.post_update(events, today, calendar_url)
                else:
                    logger.info("Sin cambios en el endpoint.")

                save_hash(state_file, current_hash)
                saved_hash = current_hash
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                logger.exception("Error durante el polling: %s", exc)
            finally:
                first_iteration = False
                await asyncio.sleep(self.config.poll_interval_hours * 3600)


if __name__ == "__main__":
    cfg = Config.load()
    bot = CalendarWatcherBot(cfg)
    bot.run(cfg.discord_token)
