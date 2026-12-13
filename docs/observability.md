# Megfigyelhetőség: metrikák, naplók, dashboard, SLI/SLO

Az `observability/` Helm chartot az Argo CD telepíti a `monitoring` namespace-be
(Application: `monitoring`). Két komponens van benne: **Prometheus** és **Grafana**.

```bash
make grafana      # http://localhost:3000 – a "SensorHub – SLOs and service health" dashboard
make prometheus   # http://localhost:9090 – Status → Targets, Alerts
```

## Metrikák
Az API a `:8000/metrics`, a worker a `:9100/metrics` végponton ad metrikát
(`src/sensorhub/metrics.py`). A Prometheus a `prometheus.io/scrape` annotációval jelölt podokat
gyűjti a `sensorhub-dev` és `sensorhub-prod` namespace-ből. Csak olvasási jogot kap, és csak
ebben a két namespace-ben (Role, nem ClusterRole).

| Metrika | Mit mutat |
|---|---|
| `sensorhub_http_requests_total{route,status}` / `_duration_seconds` | API-forgalom, hibák, késleltetés |
| `sensorhub_delivery_attempts_total{result}` | kézbesítési kísérletek: success / retry / dead |
| `sensorhub_delivery_e2e_latency_seconds` | esemény beérkezése → sikeres kézbesítés |
| `sensorhub_queue_depth`, `sensorhub_queue_oldest_age_seconds` | a sor mérete és a legrégebbi elem kora |
| `sensorhub_build_info{version}` | melyik verzió fut (a verzióváltás a dashboardon is látszik) |

## Naplók
Minden komponens egysoros JSON-t ír a stdoutra (`src/sensorhub/logs.py`), benne a
`request_id`, `delivery_id`, `event_id` mezőkkel. Így egy esemény útja végigkövethető:
```bash
kubectl -n sensorhub-prod logs deploy/sensorhub-worker | jq 'select(.delivery_id=="<id>")'
kubectl -n sensorhub-prod logs deploy/sensorhub-api   | jq 'select(.status >= 500)'
```
Külön naplógyűjtő (Loki) nincs: egy gépes környezetben a `kubectl logs` + `jq` elég.

## SLI-k és SLO-k (`observability/files/rules.yml`)

| SLI | Definíció | SLO (30 nap) | Hibakeret |
|---|---|---|---|
| Fogadás rendelkezésre állása | a `POST /api/v1/events` kérések hány %-a **nem** 5xx | 99,5 % | 0,5 % |
| Kézbesítési késleltetés | a sikeres kézbesítések hány %-a érkezik meg 30 mp-en belül | 95 % | 5 % |

Miért ezek: a felhasználó (az eszköz) két dolgot tapasztal: hogy az eseményét elfogadták-e,
és hogy a riasztás időben megérkezett-e a célhoz.

## Riasztások
| Riasztás | Mikor szól |
|---|---|
| `SensorHubIngestErrorBudgetBurn` | a hibakeret 14,4× gyorsabban fogy (1 h és 5 m ablakban is) – ~2 nap alatt elfogyna |
| `SensorHubDeliveryLatencyBudgetBurn` | ugyanez a késleltetési SLO-ra |
| `SensorHubDeadLetters` | egy kézbesítés végleg elbukott (dead) |
| `SensorHubDeliveryBacklog` | a legrégebbi várakozó kézbesítés > 5 perce vár |
| `SensorHubComponentDown` | egy pod metrikái nem érhetők el |

A szabályokat a CI `promtool test rules` paranccsal teszteli (`observability/files/rules-test.yml`):
10 % hibás forgalomra szól, egészséges forgalomra nem.
Értesítést (Alertmanager) nem küldünk: a riasztások a Prometheus *Alerts* oldalán látszanak.

## Eredmények (mérve, 2026-12-13)

| Ellenőrzés | Eredmény |
|---|---|
| Gyűjtött célpontok | 6/6 `up` (dev: 1 API + 1 worker, prod: 2 + 2) |
| SLI-k normál forgalomnál | rendelkezésre állás 100 %, kézbesítés ≤ 30 s: 100 % (dev és prod) |
| Szabálytesztek (`promtool`, CI-ban is) | 10 % hibás forgalom → burn-rate riasztás szól; hibamentes → nem szól, SLI = 1 |
| Élő riasztás-próba (dev) | a mock fogadó hibára állítva → 15 újrapróbálás, 2 `dead` → `SensorHubDeadLetters` **273 s** után `firing`; fogadó vissza + replay → mind a 2 kézbesült, 0 `dead` |
| Verzióváltás a dashboardon | a „Running version” panel a `sensorhub_build_info` alapján mutatja (pl. `sha-54b7add`) |
| Az élő ellenőrzés hibát talált | az SLI 5xx nélkül üres volt 100 % helyett → javítva, teszt védi |
