# Ellátási lánc, biztonsági vizsgálat, SBOM, titokkezelés

## A pipeline (`.github/workflows/ci.yml`)

```
lint ──────┐
test ──────┼─▶ image: build ─▶ Trivy kapu ─▶ push (GHCR) ─▶ SBOM ─▶ cosign sign + attest ─▶ verify ─▶ smoke
security ──┘   (gitleaks: titkok a teljes historyban · Trivy: függőségek a uv.lock-ból)
```

| Lépés | Eszköz | Mi bukik el? |
|---|---|---|
| Titokkeresés | gitleaks (a teljes git history, checksummal ellenőrzött bináris) | bármilyen talált titok |
| Függőségvizsgálat | Trivy `fs` a `uv.lock`-on | javítható HIGH/CRITICAL |
| Dockerfile lint | hadolint | bármilyen szabálysértés |
| Image-vizsgálat | Trivy `image`, **publikálás előtt** | javítható HIGH/CRITICAL |
| SBOM | Syft → SPDX + CycloneDX, a feltöltött digestről | – |
| Aláírás | cosign keyless (Sigstore, GitHub OIDC) | ha az ellenőrzés nem sikerül |
| Provenance | BuildKit SLSA provenance (`mode=max`) | – |

PR-on minden ellenőrzés lefut, de nem pushol és nem ír alá semmit.
A riportok (SARIF) a GitHub **Security → Code scanning** fülön jelennek meg.

## Artifactkezelés

- **Egy image, digest szerint azonosítva**: `ghcr.io/busdave/sensorhub@sha256:…`.
  A tagek: `sha-<rövid>` (minden main commit), `main`, és kiadáskor `X.Y.Z` / `X.Y`.
  Telepítéskor mindig a **digest** a mérvadó (a tag elmozdulhat, a digest nem).
- **Ugyanaz az artifact megy végig**: a smoke teszt a CI-ban a frissen publikált digestet
  húzza le, nem buildel újra; a dev → prod előléptetés is ugyanazt a digestet viszi tovább (4. fázis).
- **Multi-arch**: `linux/amd64` (CI, szerverek) és `linux/arm64` (Apple Silicon fejlesztői gép).
- **Reprodukálható build**: a base image-ek digestre pinelve, a Python-függőségek a `uv.lock`
  szerint (`--frozen`), a GitHub Actionök commit SHA-ra pinelve; mindezt a Dependabot frissíti PR-ban.

## Aláírás ellenőrzése

```bash
IMAGE=ghcr.io/busdave/sensorhub@sha256:<digest>
cosign verify "$IMAGE" \
  --certificate-identity-regexp '^https://github.com/BusDave/devops_beadando/\.github/workflows/ci\.yml@refs/(heads/main|tags/v.*)$' \
  --certificate-oidc-issuer https://token.actions.githubusercontent.com
# SBOM attestáció lekérése:
cosign verify-attestation "$IMAGE" --type spdxjson \
  --certificate-identity-regexp '...ugyanaz...' \
  --certificate-oidc-issuer https://token.actions.githubusercontent.com \
  | jq -r .payload | base64 -d | jq '.predicate.packages | length'
```

Keyless aláírás: **nincs tárolt privát kulcs**, amit el lehetne lopni. Az aláíró identitás
maga a workflow (OIDC token), a tanúsítvány rövid életű, az aláírás a nyilvános Rekor
átláthatósági naplóba kerül.

## Sérülékenység-kezelési szabály

- A kapu **javítható** HIGH/CRITICAL hibára bukik. Javítás nélküli (unfixed) hibán nem lehet
  segíteni frissítéssel – ezeket a SARIF riport és a Security fül mutatja, a Dependabot hozza
  a javítást, amint megjelenik.
- Ha egy javítható hibát mégis el kell fogadni, a `.trivyignore`-ba kerül **indoklással és
  lejárati dátummal** (`exp:YYYY-MM-DD`), PR-ban, így auditálható.
- Az image csökkentett támadási felülettel készül: nem-root user, nincs `pip` és fordító a
  runtime-ban, a buildkori OS-biztonsági frissítések telepítve.

### Mérés (2026-12-13, helyben, Trivy 0.77.0)

| Image | javítható HIGH/CRIT | összes HIGH |
|---|---|---|
| `python:3.13-slim-bookworm` + pip | 19 érintett csomag (glibc, util-linux, zlib, PAM, a pip által vendorolt urllib3/msgpack/setuptools) | – |
| `python:3.13-slim-trixie`, pip nélkül | 9 (glibc, openssl, zstd) | 56 |
| + `apt-get upgrade` a buildben (**jelenlegi**) | **0** | 47 (javítás még nincs) |

## Titokkezelés

| Titok | Hol él | Hogyan kerül a futó rendszerbe |
|---|---|---|
| Registry push jog | `GITHUB_TOKEN` – futásonként kiadott, rövid életű | a GitHub adja, nincs tárolva |
| Image-aláírás | nincs kulcs (keyless OIDC) | – |
| Admin token, DB jelszó (helyi) | `compose.yaml` alapértékek, nyilvánvalóan hamis `local-dev-*` | `.env`-vel felülírható, a `.env` gitignore-olt |
| Admin token, DB jelszó (k8s) | sehol a Gitben: klaszterenként véletlenszerűen generálva | `scripts/bootstrap.sh` → Kubernetes Secret, a chart csak a nevére hivatkozik (ADR 0005) |
| Eszközkulcsok | csak SHA-256 hash az adatbázisban | egyszer jelenik meg létrehozáskor |
| Célpont aláíró titkok | adatbázisban (az aláíráshoz kell az eredeti) | egyszer jelenik meg létrehozáskor |

Védelmi vonalak: `.gitignore` (`.env`, kulcsfájlok) → gitleaks a CI-ban a teljes historyra →
GitHub secret scanning + push protection a repón.
A `.gitleaks.toml` csak a nyilvánvalóan hamis teszt/fejlesztői értékeket engedi át.
