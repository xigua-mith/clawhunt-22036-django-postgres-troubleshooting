ARG PYTHON_IMAGE=python:3.12.16-slim-trixie

FROM ${PYTHON_IMAGE} AS build
ARG PIP_INDEX_URL=https://pypi.org/simple
WORKDIR /build
COPY requirements.txt .
# --require-hashes：版本和内容都锁定，任何依赖被替换都会使构建失败。
COPY wheelhouse/ /wheels/
RUN python3 -m venv /venv \
 && if [ -n "$(find /wheels -name '*.whl' -print -quit)" ]; then export PIP_NO_INDEX=1; fi \
 && /venv/bin/pip install --no-cache-dir --disable-pip-version-check \
      --index-url "$PIP_INDEX_URL" --find-links=/wheels --only-binary=:all: --require-hashes -r requirements.txt

FROM ${PYTHON_IMAGE}
ENV PATH=/venv/bin:$PATH PYTHONPATH=/app PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 \
    DJANGO_SETTINGS_MODULE=config.settings
RUN groupadd --gid 10001 app \
 && useradd --uid 10001 --gid app --no-create-home --home-dir /tmp --shell /usr/sbin/nologin app \
 && install -d -o app -g app /srv/media /srv/static
COPY --from=build /venv /venv
WORKDIR /app
COPY manage.py gunicorn.conf.py ./
COPY assets ./assets
COPY config ./config
COPY ops ./ops
# collectstatic 只需要能加载 settings，这里的占位值不会进入运行环境。
RUN DJANGO_SECRET_KEY="$(python -c 'import secrets; print(secrets.token_hex(32))')" \
    DB_NAME=build DB_USER=build DB_PASSWORD="$(python -c 'import secrets; print(secrets.token_hex(16))')" \
    python manage.py collectstatic --noinput
USER app
EXPOSE 8000
CMD ["gunicorn", "config.wsgi:application", "--config", "gunicorn.conf.py"]
