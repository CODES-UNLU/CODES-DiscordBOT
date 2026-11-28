FROM python:3.14-slim

# Todas las dependencias tienen wheels precompilados para Python 3.14 (x86_64 y
# arm64), así que no hace falta instalar compiladores en la imagen.
WORKDIR /app

# Copiar e instalar las dependencias de Python
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# Copiar el código del bot y la configuración
COPY bot.py .
COPY config.json .

# Comando para ejecutar el bot
CMD ["python", "bot.py"]
