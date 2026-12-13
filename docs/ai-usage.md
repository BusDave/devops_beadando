# AI-támogatott munkafolyamat

Eszköz: Claude Code (Anthropic) a terminálban, a repository-n dolgozva.
Ez a dokumentum folyamatosan bővül; minden fázisnál rögzítem, mit javasolt az AI,
mit fogadtam el, mit ellenőriztem és mit javítottam.

## Munkamód
- Az AI javaslatokat tett (nyelv, téma, architektúra), a döntéseket én hoztam meg
  (pl. IoT-domain, Python, GitHub, 8 GB RAM-hoz igazított stack).
- Az AI által írt kódot nem fogadom el futtatás nélkül: minden változtatás után
  `make lint` + `make test`, és a futó stacken `make smoke`.

## 1. fázis – az ellenőrzés során talált és javított hibák

| Hiba | Hogyan derült ki | Javítás |
|---|---|---|
| Az autogenerált Alembic `downgrade` nem törölte az enum típusokat → downgrade után az upgrade elhasalt volna | kézi upgrade→downgrade→upgrade próba | enum drop a downgrade-be + automatikus teszt (`test_upgrade_downgrade_upgrade`) |
| A cooldown szabályonként globális volt: az egyik üvegház riasztása 2 percre elnémította a többiét | a futó demóban egy kényszerített esemény nem váltott ki riasztást | `rule_cooldowns` tábla (szabály+eszköz), 0002 migráció adatmigrációval, új teszt |
| Replay után az `attempt_no` újraindul, így a próbálkozás-napló sorrendje kétértelmű lett | e2e teszt írása közben | napló sorrendje beszúrási sorrend (`id`) szerint |
| Nem létező base image tag (`uv:0.13-python3.13-…`) | `docker compose build` hibája | hivatalos python:slim + pinelt `uv` bináris |
| Szinkron DB-hívás `async` végpontban (event loop blokkolása) | kódáttekintés | `run_in_threadpool` |

## 2. fázis – ellenőrzés és javítások

| Téma | Mi történt | Döntés |
|---|---|---|
| Actionök verziói | az AI emlékezetből régebbi főverziókat írt volna | a GitHub API-ból lekérdezett aktuális release-ek, commit SHA-ra pinelve; az inputokat az `action.yml`-ből ellenőriztem |
| Image-sérülékenységek | az első Trivy-futás 19 csomagban talált javítható HIGH hibát; a táblázatos kimenet levágása miatt elsőre csak a Python-csomagok látszottak | JSON-kimenettel teljes lista; a hibák a `pip` vendorolt csomagjaiból és a bookworm alapból jöttek → trixie, pip törlése, biztonsági frissítések → 0 |
| Trivy GitHub Action | harmadik féltől származó Action helyett a hivatalos konténer-image digestre pinelve | kisebb ellátásilánc-kockázat |

## 3. fázis – ellenőrzés és javítások

| Téma | Mi történt | Döntés |
|---|---|---|
| Túltervezés | az AI a kurzustól eltérő eszközöket javasolt (k3d, Kustomize, Sealed Secrets); a korábbi challenge-ekkel összevetve túl sok új eszköz lett volna | visszaváltottam a kurzus eszközeire (kind, Helm), a titkokat egyszerűbben, generálva kezelem (ADR 0005) |
| Indulási összeomlás | a Kubernetes service-link env-változói (`SENSORHUB_WORKER_METRICS_PORT=tcp://…`) ütköztek az app `SENSORHUB_*` beállításaival | `enableServiceLinks: false` minden podon |
| 29 percig lógó migráció | a Postgres-pod újraindulásakor a kapcsolódás egy megszűnt pod felé lógott, a psycopgnak nincs alap timeoutja | `connect_timeout=5` + TCP keepalive minden DB-kapcsolaton |
| Elérhetetlen ingress | az AI a k3s ServiceLB-t memóriaspórolás miatt kikapcsolta, de pont ezen át érhető el az ingress | ez is szerepet játszott a k3d elhagyásában; port-forward ingress helyett |
| Visszaállítás migrációval | a régi verzió `alembic upgrade head`-je elhasalna egy újabb sémán | `sensorhub.migrate`: ilyenkor kihagyja a migrációt; két integrációs teszt védi |

## 4. fázis – ellenőrzés és döntések

| Téma | Mi történt | Döntés |
|---|---|---|
| Prod-kiadás újraépítéssel | az első terv a tagre újra buildelt volna; így a prod más digestet kapott volna, mint ami dev-ben futott | a tag nem épít: a commit már tesztelt image-ét címkézi fel, és a CI ellenőrzi, hogy a digest nem változott |
| CI-jogosultság PR-nyitáshoz | az AI be akarta kapcsolni, hogy a GitHub Actions PR-t nyithasson és **hagyhasson jóvá**; ezt az eszköz engedélykérésre megállította | ezt a beállítást én döntöm el; a release job enélkül is működik (link a PR megnyitásához) |
| Self-heal | mérés: kézi `kubectl scale` → 1 mp alatt visszaállt | bekerült a runbookba bizonyítékként |

## 5. fázis – ellenőrzés és döntések

| Téma | Mi történt | Döntés |
|---|---|---|
| Terjedelem | a kért minimumra szűkítettem: Prometheus + egy Grafana dashboard; Loki, Alertmanager, Tempo nincs | naplók: JSON + `kubectl logs \| jq` (docs/observability.md) |
| Üres SLI hiba nélkül | élő ellenőrzéskor a rendelkezésre állási SLI *üres* volt, mert 5xx híján a hibás kérések idősora nem létezik | `or … * 0` a szabályban + promtool teszt, ami hibamentes forgalomra 100 %-ot vár |
| Grafana OOM | 256 MiB-os limitnél induláskor OOMKilled (3 újraindulás) | 512 MiB limit; mérés alapján |

## 6. fázis – a helyreállítási próbán talált hibák

| Hiba | Hogyan derült ki | Javítás |
|---|---|---|
| A mentés ellenőrzése és a visszaállítás `kubectl exec` stdinen át elakadt, majd csonka fájlt kapott | a próbán: `pg_restore: could not read from input file` | `kubectl cp` + méretellenőrzés |
| Futó app mellett a `pg_restore --clean` holtpontra jutott | a próbán: `deadlock detected` (a `--single-transaction` miatt az adat nem sérült) | karbantartási ablak: Argo auto-sync szünet, API/worker 0 replika |
| A smoke teszt egy másik (demo) szabály kézbesítését nézte | visszaállítás után a teszt hamisan elbukott | a teszt a saját céljának kézbesítését vizsgálja |
| Visszaállított demo cél régi aláíró titokkal | `401 invalid signature`, dead kézbesítések | runbook-lépés; replay-jel mind kézbesült |

## Incidens: kiszivárgott helyi kubeconfig

A kind OpenTofu-provider a klaszter kubeconfigját (admin kulccsal) az `infra/` mappába írta, és az
AI parancslánca a gitleaks figyelmeztetése ellenére commitolta és pusholta. A kulcs csak a gépen,
`127.0.0.1`-en futó helyi klaszterhez volt jó. Teendők: CI leállítva, a commit javítva és
force-pusholva (az én jóváhagyásommal), `infra/*-config` és `*.tfstate` gitignore-ba, a klaszter
újraépítve (új kulcs), adatok mentésből visszaállítva. Tanulság: a titokkeresés eredménye
*megállítja* a commitot (`gitleaks … && git commit`), nem csak figyelmeztet.

## Visszamenőleges egyszerűsítés

Az 5. fázis közben átnéztem az egész projektet, és kivettem, amit a feladat nem kér:
image-aláírás és attestation (cosign), BuildKit provenance, második SBOM-formátum (CycloneDX),
SARIF-feltöltés, hadolint, Dependabot, NetworkPolicy. A CI így rövidebb és könnyebben
megvédhető; a pontozás minden elemét (teszt, scan, SBOM, titokkezelés) továbbra is lefedi.

## Amit tudatosan nem vettem át
- *(a további fázisokban bővül)*
