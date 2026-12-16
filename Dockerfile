FROM python:3.11-slim
WORKDIR /app
# The assignment engine measures Arabic with Noto Sans Arabic; without the font
# the layout gate refuses the deck, so this install is not optional.
RUN apt-get update && apt-get install -y --no-install-recommends fonts-noto-core \
    && rm -rf /var/lib/apt/lists/*
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY . .
ENV PORT=7860
CMD ["sh","-c","cd app && gunicorn -w 2 -k gthread --threads 8 --timeout 300 -b 0.0.0.0:${PORT} main:app"]
