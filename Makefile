COMPOSE := docker compose --env-file .env -f compose/dev.yml

.PHONY: up down reset audit-partitions demo demo-down demo-reset demo-check

up: .env
	$(COMPOSE) up -d --wait --wait-timeout 240

down: .env
	$(COMPOSE) --profile distributed down --remove-orphans

reset: .env
	$(COMPOSE) --profile distributed down --remove-orphans --volumes

# Local demo (DEP-014): needs arkaa-platform and arkaa-web checked out next to arkaa-deploy
# (or PLATFORM_SRC / WEB_SRC in .env pointing at them).
demo: .env
	$(COMPOSE) --profile demo up -d --build --wait --wait-timeout 600
	$(COMPOSE) --profile seed run --rm --no-deps demo-seed
	@echo "Arkaa demo: http://localhost:4200  (user tenant-admin, password dev-only-password; synthetic data)"

demo-down: .env
	$(COMPOSE) --profile demo --profile distributed down --remove-orphans

demo-reset: .env
	$(COMPOSE) --profile demo --profile distributed down --remove-orphans --volumes

# Health check of the running demo (DEP-015): containers, sign-in, session and screen APIs.
demo-check: .env
	bash scripts/demo.sh status

audit-partitions: .env
	$(COMPOSE) --profile maintenance run --rm audit-partitions

.env: .env.example
	@test -f $@ || cp $< $@
