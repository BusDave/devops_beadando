# Runbook: mentés, visszaállítás, helyreállítás

## Mentés
```bash
make backup ENV=prod        # → backups/prod-<UTC idő>.dump (pg_dump, gitignore-olt)
```
A mentés alkalmazásadatot tartalmaz (eszközkulcs-hashek, célok aláíró titkai): Gitbe és
megosztott helyre nem kerülhet.

## Visszaállítás
```bash
make restore ENV=prod FILE=backups/prod-<idő>.dump
```
A `scripts/db.sh restore` lépései (karbantartási ablak, ~7 mp):
1. Argo CD auto-sync szüneteltetése (különben a self-heal azonnal visszaindítaná az appot);
2. API és worker leállítása (0 replika) – futó kapcsolatok mellett a `pg_restore --clean` holtpontra jut;
3. `pg_restore --clean --single-transaction`: **vagy minden visszaáll, vagy semmi**;
4. replikák vissza, auto-sync vissza (`gitops/applications.yaml`), várakozás az API-ra.

Egy hibás visszaállítás az adatbázist változatlanul hagyja (próbán ellenőrizve).

## Teljes környezet elvesztése (próba: 2026-12-13)
```bash
kind delete cluster --name sensorhub    # a hiba szimulálása: minden elveszik
make cluster-up                         # OpenTofu + bootstrap + Argo CD
make gitops-status                      # mindhárom alkalmazás Synced/Healthy?
make restore ENV=prod FILE=backups/prod-<idő>.dump
make k8s-smoke ENV=prod
```
| Lépés | Mért idő / eredmény |
|---|---|
| `make cluster-up` (klaszter + namespace-ek + új titkok + Argo CD) | 115 s |
| minden alkalmazás Synced/Healthy (a Gitből, kézi lépés nélkül) | 365 s az üres géptől |
| `tofu plan` újra | „No changes” (idempotens) |
| visszaállítás | 7 s; 5084 esemény, 345 kézbesítés, 7 eszköz – az esemény-azonosítók md5-je **egyezik** a mentés előttivel; séma `0002` |
| smoke teszt prodon | OK |

Második próba ugyanígy (a klaszter újraépítése kulcscsere miatt, `tofu destroy` + `make cluster-up`):
113 s klaszter, 348 s minden Healthy, 8 s visszaállítás, 5694 esemény, md5 egyezik, smoke OK.

Helyreállítási célok ebből: **RPO** = a legutóbbi mentés kora (a mentés kézi/ütemezhető);
**RTO** ≈ 7 perc (klaszter + szinkron + visszaállítás).

### Új klaszterbe állítva: célok aláíró titkai
A célok titkai az adatbázisban vannak, így a mentéssel együtt visszajönnek – valódi (külső)
fogadóknál ez a helyes működés. A demó mock receiver titka viszont klaszterenként új, ezért a
visszaállított `demo-receiver` célra a kézbesítések `401 invalid signature` miatt `dead`
állapotba kerültek (ezt a `SensorHubDeadLetters` riasztás jelzi). Javítás és újraküldés:
```bash
NEW=$(kubectl -n sensorhub-prod get secret sensorhub-secrets -o jsonpath='{.data.demo-signing-secret}' | base64 -d)
kubectl -n sensorhub-prod exec postgres-0 -- psql -U sensorhub -d sensorhub \
  -c "update targets set signing_secret='$NEW' where name='demo-receiver'"
# majd: POST /api/v1/deliveries/replay?target_id=<demo-receiver id>  → {"replayed": 7}, mind a 7 sikeres lett
```

## Egyéb hibák és a rendszer viselkedése
| Hiba | Viselkedés | Bizonyíték |
|---|---|---|
| A cél nem elérhető / 5xx | újrapróbálás exponenciális várakozással, a végén `dead` + riasztás; replay után kézbesül | `tests/integration/test_flows.py` (flow2, unreachable target); Compose-próba: 503, 503, 503, 204 |
| Worker leáll kézbesítés közben | a lease lejár, egy másik worker átveszi; legalább egyszeri kézbesítés | `test_flows.py` (lease takeover, worker down) |
| Pod/kézi módosítás a klaszterben | Argo CD self-heal visszaállítja a Git szerinti állapotra | 1 s alatt (release-and-rollback.md) |
| Hibás kiadás | `git revert` → Argo CD az előző digestet telepíti | release-and-rollback.md |
