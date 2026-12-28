# Makefile for common Django tasks. Everything runs inside Docker (see compose.yaml).

# Build the image with the host user's IDs so files written to the bind mount keep the right owner
export HOST_UID := $(shell id -u)
export HOST_GID := $(shell id -g)

RUN = docker compose run --rm app

.PHONY: help build up down server migrate makemigrations import categories categorize uncategorized messages test test-cov seed shell bash manage format lint lock clean destroy

help:
	@echo "Available commands (all run in Docker):"
	@echo "  make build          - Build the development image"
	@echo "  make server         - Run the development server on http://localhost:8000"
	@echo "  make down           - Stop all containers"
	@echo "  make migrate        - Run database migrations"
	@echo "  make makemigrations - Create new migrations"
	@echo "  make import         - Import statement PDFs from samples/ (or DIR=...)"
	@echo "  make categories     - Create the starter categories and transaction type rules"
	@echo "  make categorize     - Apply the rules (FROM=YYYY-MM-DD TO=YYYY-MM-DD ARGS=--overwrite-manual)"
	@echo "  make uncategorized  - List the most frequent uncategorised counterparties"
	@echo "  make messages       - Update and compile Czech translations"
	@echo "  make test           - Run tests"
	@echo "  make test-cov       - Run tests with HTML coverage report"
	@echo "  make seed           - Seed database with test data"
	@echo "  make shell          - Open Django shell_plus"
	@echo "  make bash           - Open a shell in the app container"
	@echo "  make manage ARGS=.. - Run any manage.py command"
	@echo "  make format         - Format code with black and ruff"
	@echo "  make lint           - Check formatting, lint and types"
	@echo "  make lock           - Regenerate locked requirements*.txt from requirements*.in"
	@echo "  make clean          - Remove Python and tool caches"
	@echo "  make destroy        - Stop containers and delete the database volume"

build:
	docker compose build

server up:
	docker compose up app

down:
	docker compose down

migrate:
	$(RUN) python manage.py migrate

makemigrations:
	$(RUN) python manage.py makemigrations

import:
	$(RUN) python manage.py import_statements $(or $(DIR),samples)

categories:
	$(RUN) python manage.py create_categories

categorize:
	$(RUN) python manage.py categorize $(if $(FROM),--from $(FROM)) $(if $(TO),--to $(TO)) $(ARGS)

uncategorized:
	$(RUN) python manage.py uncategorized $(ARGS)

messages:
	$(RUN) sh -c "python manage.py makemessages -l cs --ignore=htmlcov && python manage.py compilemessages"

test:
	$(RUN) pytest -v

test-cov:
	$(RUN) pytest --cov --cov-report=html

seed:
	$(RUN) python manage.py seed_db

shell:
	$(RUN) python manage.py shell_plus

bash:
	$(RUN) bash

manage:
	$(RUN) python manage.py $(ARGS)

format:
	$(RUN) sh -c "black . && ruff check --fix ."

lint:
	$(RUN) sh -c "black --check . && ruff check . && mypy ."

lock:
	$(RUN) sh -c "pip-compile -q --strip-extras --allow-unsafe -o requirements.txt requirements.in \
		&& pip-compile -q --strip-extras --allow-unsafe -o requirements-dev.txt requirements-dev.in"
	docker compose build app

clean:
	find . -type d -name "__pycache__" -exec rm -rf {} +
	find . -type f -name "*.py[co]" -delete
	find . -type d -name "*.egg-info" -exec rm -rf {} +
	rm -rf htmlcov/ .coverage .pytest_cache/ .mypy_cache/ .ruff_cache/

destroy:
	docker compose down --volumes
