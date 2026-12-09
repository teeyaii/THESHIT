FROM python:3.12-slim-bookworm
RUN apt-get update && apt-get install -y --no-install-recommends libpango-1.0-0 libpangoft2-1.0-0 libharfbuzz-subset0 fonts-thai-tlwg fonts-noto-core && rm -rf /var/lib/apt/lists/*
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY app.py engine.py importer.py guard.py ./
COPY static ./static
COPY examples/custom.json ./examples/custom.json
ENV R18_REQUIRE_AUTH=1 R18_DB=/data/lab.sqlite3 PORT=8000
RUN useradd --uid 10001 --no-create-home lab && install -d -o lab -g lab /data
USER lab
EXPOSE 8000
CMD ["sh","-c","exec python -m uvicorn app:app --host 0.0.0.0 --port ${PORT} --workers 1"]
HEALTHCHECK --interval=30s --timeout=5s CMD python -c "import os, urllib.request; urllib.request.urlopen('http://127.0.0.1:'+os.getenv('PORT','8000')+'/healthz',timeout=3).read()"
