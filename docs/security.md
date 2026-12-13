# Artifactkezelés, biztonsági vizsgálat, SBOM, titokkezelés

## Pipeline (`.github/workflows/ci.yml`)

| Lépés | Eszköz | Mikor bukik el a build? |
|---|---|---|
| Titokkeresés a teljes git historyban | gitleaks (`.gitleaks.toml`) | bármilyen talált titok |
| Image sérülékenységvizsgálat **publikálás előtt** | Trivy | javítható HIGH/CRITICAL sérülékenység |
| SBOM a feltöltött image-ről | Syft → SPDX JSON (CI artifact + GitHub Release melléklet) | – |

## Artifactkezelés

- Egy image, a GHCR-ben: `ghcr.io/busdave/sensorhub`. Tagek: `sha-<rövid>` (minden main
  commit), `main`, kiadáskor `X.Y.Z`. **Telepítéskor mindig a digest számít** (a tag mozoghat).
- Ugyanaz az artifact megy végig: a CI smoke tesztjei a frissen feltöltött digestet futtatják,
  a dev → prod előléptetés ugyanazt a digestet viszi tovább, a kiadás nem épít újra.
- Reprodukálható build: base image-ek digestre pinelve, Python-függőségek a `uv.lock` szerint,
  Actionök commit SHA-ra, CLI-eszközök verzióra + checksumra pinelve.
- Multi-arch (`amd64` + `arm64`), mert a fejlesztői gép Apple Silicon.

## Sérülékenység-kezelés

A kapu a **javítható** HIGH/CRITICAL hibára bukik; javítás nélküli hibán frissítéssel nem lehet
segíteni. Mérés (2026-12-13, Trivy 0.77.0):

| Image | Javítható HIGH/CRITICAL |
|---|---|
| `python:3.13-slim-bookworm` + pip | 19 érintett csomag (glibc, util-linux, zlib, PAM, a pip vendorolt urllib3/msgpack/setuptools csomagjai) |
| `python:3.13-slim-trixie`, pip nélkül | 9 (glibc, openssl, zstd) |
| + `apt-get upgrade` a buildben (**jelenlegi**) | **0** |

Az image ezen felül: nem-root user, nincs `pip` és fordító a runtime-ban.

## Titokkezelés

| Titok | Hol van | Hogyan jut a futó rendszerbe |
|---|---|---|
| Registry push jog | `GITHUB_TOKEN`: futásonként kiadott, rövid életű | a GitHub adja, sehol nincs tárolva |
| Admin token, DB jelszó, demo aláíró titok (k8s) | sehol a Gitben | `scripts/bootstrap.sh` klaszterenként véletlen értéket generál → Kubernetes Secret; a chart csak a nevére hivatkozik |
| Grafana admin jelszó | sehol a Gitben | ugyanígy, `bootstrap.sh` generálja |
| Helyi Compose értékek | `compose.yaml`, nyilvánvalóan hamis `local-dev-*` értékek | `.env`-vel felülírható (gitignore-olt) |
| Eszközkulcsok | csak SHA-256 hash az adatbázisban | létrehozáskor egyszer látható |

Védelmi vonalak: `.gitignore` → gitleaks a CI-ban → GitHub secret scanning + push protection.
