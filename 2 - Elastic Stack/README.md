# 2. část – Elastic Stack

## Úvod

- Jaké téma semestrální práce popisuje?
- Co vše se čtenář v práci dozví?
- Co není součástí práce, ale vzhledem k tématu by mohlo být, a proč to nebylo zahrnuto?

## Data

Shrnutí hlavních zjištění z analýzy dat, podrobně viz `data/analyza_dat.ipynb`.

### Zdroje dat

Zdroj a licence každé datové sady.

### Formát dat

### Provedené úpravy dat

## Konfigurace

Verze Elastic Stacku, počet uzlů, pipeline Logstashe, šablony mapování, zabezpečení a kontrola rozložení dat.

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

## Dotazy

Dotazy jsou v souboru `elk/queries/queries.txt`.

## Vizualizace

Popis vizualizací je v souboru `results/README.md`.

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
