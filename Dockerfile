# Development image: all tooling runs inside this container, nothing is installed on the host.
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    PIP_ROOT_USER_ACTION=ignore

# git for the devcontainer, postgresql-client for `manage.py dbshell`,
# gettext for `manage.py makemessages/compilemessages`
RUN apt-get update \
    && apt-get install -y --no-install-recommends git postgresql-client gettext \
    && rm -rf /var/lib/apt/lists/*

# Match the host user's UID/GID so files created in the bind mount stay owned by the developer
ARG UID=1000
ARG GID=1000
# (macOS users have GID 20, which already exists in Debian, so reuse an existing group)
RUN (getent group "${GID}" || groupadd --gid "${GID}" app) \
    && useradd --uid "${UID}" --gid "${GID}" --create-home app

WORKDIR /app
COPY requirements.txt requirements-dev.txt ./
RUN pip install -r requirements-dev.txt

USER app
EXPOSE 8000
CMD ["python", "manage.py", "runserver", "0.0.0.0:8000"]
