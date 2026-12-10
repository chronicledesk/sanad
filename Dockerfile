FROM python:3.11-slim
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY . .
ENV PORT=8080
CMD ["sh","-c","cd app && gunicorn -w 2 -k gthread --threads 8 --timeout 300 -b 0.0.0.0:${PORT} main:app"]
