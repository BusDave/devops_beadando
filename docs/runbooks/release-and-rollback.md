# Runbook: kiadás, élesítés, visszaállítás

A kívánt állapot a Gitben van (`main`): `chart/` + `chart/values-<env>.yaml`.
Az Argo CD 60 mp-enként (és minden élő változásra) összeveti és alkalmazza.

## Dev – automatikus
1. PR → merge a `main`-be.
2. CI: tesztek → image → Trivy → push → aláírás → smoke (compose) → k8s (kind).
3. `promote-dev`: commit `deploy(dev): sha-xxxxxxx` → `chart/values-dev.yaml` új digest.
4. Argo CD ≤ 60 mp-en belül szinkronizál. Ellenőrzés:
   ```bash
   make gitops-status
   make k8s-smoke ENV=dev
   kubectl -n sensorhub-dev exec deploy/sensorhub-api -- \
     python -c "import urllib.request;print(urllib.request.urlopen('http://localhost:8000/healthz').read())"
   ```

## Prod – kiadás (emberi jóváhagyással)
1. Válassz egy commitot, ami **dev-ben bevált** (a main CI-ja zöld), és tageld:
   ```bash
   git tag -a v0.2.0 -m "v0.2.0" <commit> && git push origin v0.2.0
   ```
2. CI `release` job: **nem épít újra**; a commit `sha-xxxxxxx` image-ét (ugyanaz a digest, ami
   dev-ben futott) felcímkézi `0.2.0`-ra, GitHub Release + SBOM,
   majd pusholja a `release/v0.2.0` ágat (a digest a `values-prod.yaml`-ban) és PR-t nyit
   (vagy a job összefoglalójában linket ad a PR megnyitásához).
3. A PR átnézése → **merge = élesítés**. Az Argo CD telepíti; a rolling update
   (`maxUnavailable: 0`, PDB) leállás nélkül cseréli a podokat.
4. Ellenőrzés: `make gitops-status`, `make k8s-smoke ENV=prod`, `/healthz` → `version`.

## Prod – visszaállítás
```bash
git revert --no-edit <a "deploy(prod): vX" commit vagy a release PR merge commitja>
git push origin main
make gitops-status          # sensorhub-prod: Synced/Healthy az előző digesttel
make k8s-smoke ENV=prod
```
- Az adatbázist nem kell visszaállítani: a migrációk csak bővítenek, a régi verzió
  `sensorhub.migrate` lépése „database is ahead” üzenettel kihagyja a migrációt (ADR 0006).
- **Ne** `kubectl rollout undo` / `helm rollback`: a self-heal visszaírná a Git szerinti állapotra.

## Próba (2026-12-13)
| Lépés | Commit | Észlelés (Argo CD) | Kész (rolling update) | Ellenőrzés |
|---|---|---|---|---|
| v0.1.0 → prod | PR #2, `deploy(prod): v0.1.0` | 162 s | 173 s | `/healthz` → `sha-54b7add`, smoke OK |
| v0.2.0 → prod | PR #3, `deploy(prod): v0.2.0` | 55 s | 64 s | `/healthz` → `sha-4a170fc`, smoke OK |
| **rollback** v0.2.0 → v0.1.0 | `git revert` (`dc6eaa5`) | 84 s | 93 s | `/healthz` → `sha-54b7add`, migrate: „schema up to date”, smoke OK |

Az észlelési idő az Argo CD 60 s-os lekérdezési ciklusától és annak szórásától függ.

## Eltérés (drift) – automatikus helyreállás
Kézi változtatás (pl. `kubectl scale`) → az Argo CD selfHeal visszaállítja a Gitben lévő
értékre. Mérve: `kubectl -n sensorhub-prod scale deploy/sensorhub-api --replicas=5`
→ **1 mp** múlva újra 2.
