COMPOSE := docker compose --env-file .env -f compose/dev.yml

.PHONY: up down reset audit-partitions

up: .env
	$(COMPOSE) up -d --wait --wait-timeout 240

down: .env
	$(COMPOSE) --profile distributed down --remove-orphans

reset: .env
	$(COMPOSE) --profile distributed down --remove-orphans --volumes

audit-partitions: .env
	$(COMPOSE) --profile maintenance run --rm audit-partitions

.env: .env.example
	@test -f $@ || cp $< $@
