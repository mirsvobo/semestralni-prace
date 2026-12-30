# Složka elk

Obsahuje všechny konfigurační a případně specifické nebo doplňkové soubory řešení Elastic Stack. Příklad struktury pro 3 kolekce a 6 datových souborů:

```
elk/elasticsearch/config/elasticsearch.yml
elk/kibana/config/kibana.yml
elk/logstash/config/pipelines.yml
elk/logstash/config/logstash.yml
elk/logstash/pipeline/kolekce1_soubor1.conf
elk/logstash/pipeline/kolekce1_soubor2.conf
elk/logstash/pipeline/kolekce2_soubor1.conf
elk/logstash/pipeline/kolekce2_soubor2.conf
elk/logstash/pipeline/kolekce3_soubor1.conf
elk/logstash/pipeline/kolekce3_soubor2.conf
elk/logstash/template/kolekce1.json
elk/logstash/template/kolekce2.json
elk/logstash/template/kolekce3.json
elk/logstash/data
elk/setup/
elk/queries/queries.txt
```

Ve složce `setup/` jsou skripty jednorázové setup služby (hesla, certifikáty, role a uživatel pro Logstash, import dashboardu).
