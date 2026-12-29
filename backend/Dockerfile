FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

WORKDIR /app

RUN groupadd --system app && useradd --system --gid app --home /app app

# Install dependencies first so source edits don't invalidate this layer.
COPY pyproject.toml constraints.txt ./
RUN mkdir app && touch app/__init__.py \
    && pip install -e ".[dev]" -c constraints.txt \
    && rm -rf app

COPY . .
RUN chown -R app:app /app

USER app
EXPOSE 8000

# Invoked via sh so the script works even when the bind-mounted copy lacks the executable bit.
ENTRYPOINT ["sh", "./docker-entrypoint.sh"]
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
