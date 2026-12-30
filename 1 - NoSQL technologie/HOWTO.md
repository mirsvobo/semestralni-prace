# HOWTO – nasazení řešení (1. část)

## Postup nasazení

Jednotlivé kroky od `git clone` (pokud využijete GIT) po funkční řešení:

```
git clone <adresa repozitáře>
cd "<adresář repozitáře>/1 - NoSQL technologie"
cp .env.example .env
docker compose up -d
```

## Požadavky

- Minimální operační paměť:
- Otestovaná platforma (x86_64 / ARM64):

## Orientační čas nastartování

- První spuštění (včetně stažení obrazů):
- Opakované spuštění:

## Kontrolní seznam

Konkrétní příkazy a jejich očekávaný výstup, podle kterých se pozná, že řešení běží správně.

| Kontrola | Příkaz | Očekávaný výstup |
|---|---|---|
| stav všech služeb | `docker compose ps` | |
| stav clusteru a počty záznamů na uzlech | `docker compose exec <služba> /scripts/check.sh` nebo `docker compose run --rm check` | |
| přihlášení do webového rozhraní (pokud je součástí) | | |
