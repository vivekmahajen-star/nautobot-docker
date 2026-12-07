.PHONY: init up down logs ps shell dbshell backup restore destroy

init:            ## Create .env with random secrets
	./scripts/gen-secrets.sh

up:              ## Start everything
	docker compose up -d

down:            ## Stop (keeps data)
	docker compose down

logs:            ## Follow logs
	docker compose logs -f --tail=100

ps:              ## Show status/health
	docker compose ps

shell:           ## Nautobot Django shell
	docker compose exec nautobot nautobot-server nbshell

dbshell:         ## psql into the database
	docker compose exec postgres sh -c 'psql -U $$POSTGRES_USER -d $$POSTGRES_DB'

backup:          ## Dump the database to backups/
	mkdir -p backups
	docker compose exec -T postgres sh -c 'pg_dump -U $$POSTGRES_USER -d $$POSTGRES_DB' > backups/nautobot-$$(date +%Y%m%d-%H%M%S).sql

restore:         ## make restore FILE=backups/xxx.sql
	docker compose exec -T postgres sh -c 'psql -U $$POSTGRES_USER -d $$POSTGRES_DB' < $(FILE)

destroy:         ## Stop and DELETE all data volumes
	docker compose down -v
