# SensorHub – IoT eseményközvetítő szabálymotorral

[![CI](https://github.com/BusDave/devops_beadando/actions/workflows/ci.yml/badge.svg)](https://github.com/BusDave/devops_beadando/actions/workflows/ci.yml)

Eszközök (szenzorok) HTTP-n eseményeket küldenek → a rendszer eltárolja őket →
a felhasználó által megadott **szabályok** alapján (`temperature > 32 and humidity < 25`)
**megbízhatóan** értesítést küld webhook / Discord célokra: újrapróbálással,
HMAC-aláírással, dead-letter sorral és kézi újraküldéssel.

| | |
|---|---|
| Belépési pont | REST API (FastAPI, OpenAPI: `http://localhost:8000/docs`) |
| Tartós tárolás | PostgreSQL (adatok **és** feladatsor, Alembic migrációk) |
| Kiegészítő feldolgozás | háttér-worker: szabálykiértékelés + kézbesítés (retry, lease, DLQ) |
| Megfigyelhetőség | Prometheus metrikák (`/metrics`), JSON naplók, request-id |

Részletek: [architektúra](docs/architecture.md) · [felhasználói folyamatok](docs/user-flows.md) ·
[döntések (ADR)](docs/adr/) · [biztonság és ellátási lánc](docs/security.md) ·
[AI-használat](docs/ai-usage.md)

## Gyors indítás (tiszta gépen)

Előfeltétel: Docker (Docker Desktop / OrbStack / Colima) és `make`. Semmi mást nem kell telepíteni.

```bash
make up          # db + migráció + api + worker + mock fogadó
make smoke       # végponttól végpontig ellenőrzi az 1. folyamatot
make demo        # + szenzor-szimulátor (3 üvegház, 2 mp-enként mér)
make logs        # naplók
make down        # leállítás (az adatbázis megmarad) | make clean: kötet törlése is
```

| Szolgáltatás | URL |
|---|---|
| API + Swagger UI | http://localhost:8000/docs |
| Worker metrikák / health | http://localhost:9100/metrics, `/healthz` |
| Mock fogadó (mi érkezett meg) | http://localhost:8080/received |

A `compose.yaml`-ban lévő jelszavak/tokenek **csak helyi fejlesztői értékek**
(`local-dev-*`), nem valódi titkok. Felülírhatók `.env` fájllal (`.env.example`).

## Kubernetes + GitOps (kind, Helm, Argo CD)

Előfeltétel: Docker, `opentofu`, `helm`, `kubectl` (macOS: `brew install opentofu helm kubectl`).

```bash
make cluster-up            # OpenTofu: kind klaszter; majd namespace-ek, generált titkok, Argo CD
make gitops-status         # mindkét környezet Synced/Healthy? melyik image fut?
make k8s-smoke ENV=prod    # 1. folyamat port-forwardon keresztül
make grafana               # dashboard: http://localhost:3000 (SLO-k, verzió, sor)
make prometheus            # célpontok, szabályok, riasztások: http://localhost:9090
make argocd-ui             # Argo CD felület: https://localhost:8443
make chart-check           # helm lint + sémavalidálás
make cluster-down
```

A kívánt állapot a Gitben van: `chart/values-dev.yaml` (a CI frissíti minden main build után)
és `chart/values-prod.yaml` (csak kiadási PR-ral változik). Kiadás és visszaállítás:
[runbook](docs/runbooks/release-and-rollback.md). A klaszter mindkét környezettel és az
Argo CD-vel együtt ~1,8 GB RAM-ot használ.

## Fejlesztés

Előfeltétel: [uv](https://docs.astral.sh/uv/) (a Python-verziót és a függőségeket a `uv.lock` rögzíti).

```bash
make install     # uv sync --frozen
make lint        # ruff + mypy
make test        # unit + integrációs + e2e tesztek (testcontainers indít Postgrest)
make test-unit   # csak a gyors, adatbázis nélküli tesztek
```

## Használat röviden

```bash
TOKEN="authorization: Bearer local-dev-admin-token"; J='content-type: application/json'

# 1. eszköz regisztrálása – az api_key csak egyszer látszik
curl -s -XPOST localhost:8000/api/v1/devices -H "$TOKEN" -H "$J" -d '{"name":"greenhouse-1"}'

# 2. célpont (webhook) – a signing_secret csak egyszer látszik
curl -s -XPOST localhost:8000/api/v1/targets -H "$TOKEN" -H "$J" \
  -d '{"name":"ops","url":"http://mock-receiver:8080/hook","signing_secret":"local-dev-signing-secret"}'

# 3. szabály (előtte kipróbálható: POST /api/v1/rules/test)
curl -s -XPOST localhost:8000/api/v1/rules -H "$TOKEN" -H "$J" -d '{
  "name":"too-hot", "target_id":"<target id>", "cooldown_seconds":60,
  "condition":"temperature > 30 and not irrigation_on",
  "message_template":"{{ device.name }}: {{ temperature }} °C"}'

# 4. az eszköz eseményt küld
curl -s -XPOST localhost:8000/api/v1/events -H "x-device-key: <api_key>" -H "$J" \
  -d '{"temperature": 35.2, "irrigation_on": false}'

# 5. mi történt vele?
curl -s "localhost:8000/api/v1/deliveries?status=dead" -H "$TOKEN"
curl -s -XPOST localhost:8000/api/v1/deliveries/replay -H "$TOKEN"   # dead → újra
```

### Szabálynyelv

`==  !=  <  <=  >  >=`, `and / or / not`, zárójelek, számok, `"szöveg"`, `true/false/null`,
beágyazott mezők: `battery.level < 15`. Hiányzó mezővel minden összehasonlítás hamis;
eltérő típusok rendezése hamis (nem hiba). Nincs `eval`: saját tokenizáló + parser
([engine.py](src/sensorhub/rules/engine.py)).

### Aláírás ellenőrzése a fogadó oldalon

```python
expected = "sha256=" + hmac.new(secret, f"{timestamp}.".encode() + raw_body, sha256).hexdigest()
hmac.compare_digest(expected, request.headers["X-Sensorhub-Signature"])
# timestamp = X-Sensorhub-Timestamp; idempotencia kulcs: X-Sensorhub-Delivery
```

## Repository felépítése

```
src/sensorhub/
  api/            REST API (FastAPI), auth, sémák
  worker/         evaluation.py (szabályok) · delivery.py (kézbesítés) · main.py (ciklus)
  rules/          szabálynyelv: tokenizer, parser, kiértékelő, sablonok
  tools/          szenzor-szimulátor, vezérelhető mock fogadó (hibainjektálás)
  models.py       adatbázis-séma · config.py · metrics.py · logs.py
migrations/       Alembic migrációk (upgrade + downgrade)
tests/            unit · integration · e2e felhasználói folyamatok
scripts/          bootstrap.sh (klaszter + titkok) · smoke-test.sh · k8s-smoke.sh
docs/             architektúra, ADR-ek, folyamatok, AI-használat
chart/            Helm chart + values-dev.yaml / values-prod.yaml
infra/            OpenTofu: a kind klaszter (IaC)
gitops/           Argo CD AppProject + Applications (dev, prod, monitoring)
observability/    Prometheus (SLO-szabályok, riasztások + teszt) és Grafana dashboard
compose.yaml      helyi környezet · Dockerfile: egy image, több szerep
```

## Ütemterv

- [x] 1. fázis – alkalmazás, tesztek, Docker Compose, alap CI
- [x] 2. fázis – image build + GHCR, Trivy, SBOM ([részletek](docs/security.md))
- [x] 3. fázis – Kubernetes (kind), Helm chart dev/prod, titokkezelés ([ADR 0005](docs/adr/0005-kubernetes-kind-helm.md))
- [x] 4. fázis – Argo CD GitOps, verzióváltás és rollback ([runbook](docs/runbooks/release-and-rollback.md))
- [x] 5. fázis – Prometheus, Grafana dashboard, SLO-k, riasztások ([részletek](docs/observability.md))
- [x] 6. fázis – mentés/visszaállítás, helyreállítási próba ([runbook](docs/runbooks/recovery.md)), IaC: OpenTofu (`infra/`)
