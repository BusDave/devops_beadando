# SensorHub – IoT eseményközvetítő szabálymotorral

[![CI](https://github.com/BusDave/devops_beadando/actions/workflows/ci.yml/badge.svg)](https://github.com/BusDave/devops_beadando/actions/workflows/ci.yml)

Szenzorok HTTP-n méréseket küldenek → a rendszer eltárolja őket → ha egy **szabály**
illeszkedik (pl. `temperature > 32 and humidity < 25`), **megbízhatóan** értesítést küld egy
webhookra: újrapróbálással, aláírással, dead-letter sorral és újraküldéssel.

| | |
|---|---|
| Belépési pont | REST API (FastAPI, Swagger: `http://localhost:8000/docs`) |
| Tartós tárolás | PostgreSQL (adatok és feladatsor, Alembic migrációk) |
| Kiegészítő feldolgozás | háttér-worker: szabálykiértékelés + webhook-kézbesítés |

## Értékelési szempontok → hol a bizonyíték

| Terület | Bizonyíték |
|---|---|
| Rendszer és architektúra | [architektúra](docs/architecture.md) · [döntések (ADR)](docs/adr/) · [3 felhasználói folyamat](docs/user-flows.md) |
| Reprodukálható környezet | `make up` / `make cluster-up` tiszta gépen; minden verzió pinelve (`uv.lock`, image digestek, tool verziók) |
| Tesztek és CI | 116 teszt (unit, integráció, e2e folyamatok), 84 % lefedettség (kapu: 80 %) · [CI futások](https://github.com/BusDave/devops_beadando/actions) (`test-reports` artifact) |
| Artifact, scan, SBOM, titkok | [security.md](docs/security.md): GHCR, Trivy-kapu, SPDX SBOM, gitleaks, generált titkok |
| Telepítés, környezetek, rollback | `chart/` + `values-dev/prod.yaml` · [kiadás és rollback, mért próbával](docs/runbooks/release-and-rollback.md) |
| CD / GitOps | Argo CD (`gitops/`); a CI frissíti a dev-et, tag → kiadási PR → prod |
| IaC és konfiguráció | OpenTofu (`infra/`) + `scripts/bootstrap.sh` · [ADR 0007](docs/adr/0007-iac-and-config.md) |
| Metrikák, naplók, dashboard, SLO | [observability.md](docs/observability.md): Prometheus, 2 SLO, riasztások, Grafana, mért eredmények |
| Megbízhatóság, helyreállítás | [helyreállítási runbook, mért próbával](docs/runbooks/recovery.md) · 3. folyamat (hiba → replay) |
| AI-használat | [ai-usage.md](docs/ai-usage.md): mit ellenőriztem, mit javítottam |

Kötelező feltételek: tiszta környezet → a CI minden futáskor nulláról építi fel (Compose és
kind is); valódi titok nincs a Gitben → gitleaks a CI-ban, a titkokat klaszterenként generáljuk;
automatizált felhasználói folyamat → `tests/integration/test_flows.py` + smoke teszt a CI-ban.

## 1. Helyi futtatás (Docker Compose)

Előfeltétel: Docker és `make`.

```bash
make up       # adatbázis + migráció + API + worker + mock fogadó
make smoke    # végponttól végpontig ellenőrzi az 1. folyamatot
make demo     # + szenzor-szimulátor
make down     # leállítás (make clean: az adatbázist is törli)
```
API: http://localhost:8000/docs · mi érkezett meg a fogadóhoz: http://localhost:8080/received.
A `compose.yaml` jelszavai csak helyi értékek (`local-dev-*`). Kézi kipróbálás:
[felhasználói folyamatok](docs/user-flows.md#kipróbálás-kézzel-compose).

## 2. Kubernetes + GitOps (kind, Helm, Argo CD)

Előfeltétel: Docker, `opentofu`, `helm`, `kubectl` (macOS: `brew install opentofu helm kubectl`).

```bash
make cluster-up           # OpenTofu: klaszter → titkok, Argo CD → az Argo CD telepít mindent a Gitből
make gitops-status        # dev / prod / monitoring: Synced/Healthy? melyik image fut?
make k8s-smoke ENV=prod   # 1. folyamat a klaszterben
make grafana              # dashboard: http://localhost:3000
make backup ENV=prod      # mentés (make restore: visszaállítás)
make cluster-down
```
A kívánt állapot a Gitben van: `chart/values-dev.yaml` (a CI frissíti) és
`chart/values-prod.yaml` (csak kiadási PR-ral változik). Memória: ~2 GB.

## 3. Fejlesztés

Előfeltétel: [uv](https://docs.astral.sh/uv/).

```bash
make install   # függőségek a uv.lock szerint
make lint      # ruff + mypy
make test      # minden teszt (a testcontainers indít Postgrest)
```

## Repository

```
src/sensorhub/   api/ (REST) · worker/ (szabályok + kézbesítés) · rules/ (szabálynyelv) · tools/ (szimulátor, mock fogadó)
migrations/      adatbázis-migrációk          tests/          unit · integráció · e2e folyamatok
chart/           Helm chart + dev/prod values  gitops/         Argo CD alkalmazások
observability/   Prometheus + Grafana          infra/          OpenTofu (klaszter)
scripts/         bootstrap, smoke, mentés      docs/           architektúra, ADR-ek, runbookok, AI
```
