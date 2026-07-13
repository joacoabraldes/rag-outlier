FROM python:3.12-slim

WORKDIR /app

# Dependencias primero para cachear la layer.
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY . .

# Los modelos (embedder + reranker) se descargan al primer arranque y quedan
# cacheados acá — montar un volumen si se quiere persistir entre deploys.
ENV HF_HOME=/app/.hf_cache

EXPOSE 8000

CMD ["uvicorn", "server:app", "--host", "0.0.0.0", "--port", "8000"]
