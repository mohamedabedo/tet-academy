# One image for the API, the worker and the admin CLI (blueprint 7). No secrets are baked in:
# configuration comes from the environment at run time (non-negotiable 6).
FROM python:3.13-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PYTHONPATH=/app PIP_NO_CACHE_DIR=1
WORKDIR /app
COPY pyproject.toml requirements.lock ./
RUN python -c "import tomllib;print('\n'.join(tomllib.load(open('pyproject.toml','rb'))['project']['dependencies']))" > /tmp/req.txt \
 && pip install -r /tmp/req.txt -c requirements.lock && rm /tmp/req.txt
COPY seo_core ./seo_core
COPY seo_db ./seo_db
COPY seo_gateway ./seo_gateway
COPY seo_worker ./seo_worker
COPY seo_app ./seo_app
COPY web ./web
COPY docker/ensure_bucket.py docker/seed_demo.py ./docker/
RUN useradd --system --uid 10001 seo && rm -rf web/tests
USER seo
EXPOSE 8000
CMD ["python", "-m", "seo_app"]
