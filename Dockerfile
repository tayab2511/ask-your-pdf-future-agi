FROM python:3.13-slim-bookworm
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 \
    RAG_MODEL_DIR=/opt/rag-model RAG_TESSDATA=/usr/share/tesseract-ocr/5/tessdata \
    OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 TOKENIZERS_PARALLELISM=false RAG_RUNTIME_THREADS=1
RUN apt-get update && apt-get install -y --no-install-recommends gosu libgomp1 tesseract-ocr-eng \
    && rm -rf /var/lib/apt/lists/* \
    && groupadd -g 10001 rag && useradd -M -u 10001 -g rag rag
WORKDIR /app
COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt
COPY src/core/config.py src/core/config.py
COPY src/utills/model_files.py src/utills/model_files.py
RUN python -c "from src.utills.model_files import model_files; model_files()"
COPY main.py ./
COPY app app
COPY src src
COPY docker-entrypoint.sh /usr/local/bin/rag-entrypoint
RUN sed -i 's/\r$//' /usr/local/bin/rag-entrypoint && chmod 755 /usr/local/bin/rag-entrypoint
ENTRYPOINT ["/usr/local/bin/rag-entrypoint"]
CMD ["python", "main.py"]
