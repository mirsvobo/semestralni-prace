# HOWTO – nasazení řešení (2. část)

## Postup nasazení

Jednotlivé kroky od `git clone` (pokud využijete GIT) po funkční řešení:

```
git clone <adresa repozitáře>
cd "<adresář repozitáře>/2 - Elastic Stack"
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
| stav clusteru Elasticsearch | | |
| indexy a počty dokumentů | `GET _cat/indices?v` | |
| přihlášení do Kibany a dostupnost dashboardu | | |
