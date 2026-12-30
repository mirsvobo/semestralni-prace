# Skripty

Sem uložte inicializační skripty (spouštěné automaticky z `docker-compose.yml`) a kontrolní skript, např. `check.sh`.

Kontrolní skript vypíše stav clusteru a počty záznamů na jednotlivých shardech/uzlech. Spouští se uvnitř kontejneru (např. `docker compose exec <služba> /scripts/check.sh` nebo `docker compose run --rm check`), příkaz uveďte v `HOWTO.md`.
