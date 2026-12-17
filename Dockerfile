FROM python:3.11-slim
WORKDIR /app
# The assignment engine measures Arabic with Noto Sans Arabic and Latin with
# Liberation Sans, both by absolute path. Without either file PIL raises
# "cannot open resource" at the assemble stage, so neither install is optional.
RUN apt-get update && apt-get install -y --no-install-recommends \
        fonts-noto-core fonts-liberation \
    && rm -rf /var/lib/apt/lists/*
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY . .
ENV PORT=7860
CMD ["sh","-c","cd app && gunicorn -w 2 -k gthread --threads 8 --timeout 300 -b 0.0.0.0:${PORT} main:app"]
