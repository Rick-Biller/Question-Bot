FROM python:3.12-slim
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt \
    && python -c "import discord, nacl, davey, psycopg, cryptography"
COPY . .
CMD ["python","bot.py"]
