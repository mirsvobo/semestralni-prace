# 1. část – NoSQL databáze

## Úvod

- Jaké téma semestrální práce popisuje?
- Co vše se čtenář v práci dozví (oblasti, technologie, datové sady)?
- Co není součástí práce, ale vzhledem k tématu by mohlo být (např. více datových center, TLS, monitoring), a proč to nebylo zahrnuto?
- Verze databáze a zvolené obrazy z Docker Hub včetně odůvodnění výběru.

## Architektura

### Schéma a popis architektury

Vložte schéma architektury jako obrázek (např. z draw.io) a popište, jak architektura vypadá, proč a jak se případně liší od doporučeného používání.

### Specifika konfigurace

#### Cluster (minimálně 1)

#### Uzly (minimálně 3)

#### Sharding (minimálně 3)

#### Replikace (minimálně 3)

#### Perzistence dat (minimálně 3)

#### Distribuce dat

#### Zabezpečení

### Popis docker-compose.yml

#### Služby

| Služba | Obraz a verze | Účel v architektuře |
|---|---|---|
| | | |

#### Porty

Které porty jsou zveřejněny na hostitele, k čemu slouží a které služby jsou dostupné pouze uvnitř sítě Docker.

#### Volumes

Pojmenované volumes a připojené soubory/adresáře (bind mounts), co obsahují a která data díky nim přežijí restart kontejneru.

#### Proměnné prostředí

Použité proměnné (bez uvedení hodnot hesel), jejich význam a vazba na soubor `.env`.

#### Sítě

Použité sítě a jak se služby navzájem adresují.

#### Závislosti a pořadí startu

`depends_on` s podmínkami a definice `healthcheck` u jednotlivých služeb (jaký příkaz ověřuje připravenost a s jakými parametry).

#### Inicializační skripty

Které skripty se spouštějí, v jakém pořadí, co provádějí a jak je zajištěno, že opakované spuštění nepoškodí data.

#### Omezení prostředků

Nastavení paměti a velikosti haldy u služeb s JVM.

## Případ užití

## Výhody a nevýhody

## CAP teorém a PACELC

## Další specifika

Popište vlastnosti řešení, které se odlišují od doporučeného nasazení, případně konstatujte, že řešení odpovídá doporučenému nasazení.

## Dataset

Shrnutí hlavních zjištění z analýzy dat, podrobně viz `data/analyza_dat.ipynb`.

## Dotazy

Všech 15 dotazů ve stejné podobě jako v souboru `queries.txt`: číslo a zadání v přirozeném jazyce, přesný příkaz, výstup z konzole, vysvětlení použitých příkazů a interpretace výsledku.

### Dotaz 1

## Závěr

Pochvalné i kritické zhodnocení práce, hloubka zpracování, k jakým závěrům jste došli a co je možné s řešením dále vykonávat.

## Prohlášení o použití AI

- Použité nástroje (název a verze/model, pokud je známa):
- K čemu konkrétně byly použity:
- Co bylo nutné na výstupu opravit (kde se model mýlil):

Pokud jste v této části AI nástroje nepoužili, uveďte to zde výslovně.

## Zdroje

Všechny použité zdroje a nástroje (včetně AI nástrojů) uveďte abecedně seřazené.

1.
