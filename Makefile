COMPOSE := docker compose --env-file .env -f compose/dev.yml

.PHONY: env up down reset audit-partitions demo demo-down demo-reset demo-check

up: env
	$(COMPOSE) up -d --wait --wait-timeout 240

down: env
	$(COMPOSE) --profile distributed down --remove-orphans

reset: env
	$(COMPOSE) --profile distributed down --remove-orphans --volumes

# Local demo (DEP-014): needs arkaa-platform and arkaa-web checked out next to arkaa-deploy
# (or PLATFORM_SRC / WEB_SRC in .env pointing at them).
# Same steps as scripts/demo.sh up: pre-flight checks, image build (up to 3 tries), start, seed data.
demo: env
	bash scripts/demo.sh up

demo-down: env
	$(COMPOSE) --profile demo --profile distributed down --remove-orphans

demo-reset: env
	$(COMPOSE) --profile demo --profile distributed down --remove-orphans --volumes

# Health check of the running demo (DEP-015): containers, sign-in, session and screen APIs.
demo-check: env
	bash scripts/demo.sh status

audit-partitions: env
	$(COMPOSE) --profile maintenance run --rm audit-partitions

# .env from .env.example, with its own random service secrets (scripts/env-secrets.sh).
env:
	@bash scripts/env-secrets.sh
