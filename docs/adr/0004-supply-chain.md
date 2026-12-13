# ADR 0004 – Artifact: GHCR, Trivy-kapu publikálás előtt, SPDX SBOM

**Állapot:** elfogadva · 2026-12-13

## Döntések
- **GHCR**: ingyenes publikus repóhoz, a CI a rövid életű `GITHUB_TOKEN`-nel pushol, így nincs
  tárolt registry-jelszó. Alternatíva: Docker Hub (külön fiók és token kellene).
- **Trivy-kapu publikálás előtt**: az image előbb csak helyben épül és szkennelődik, csak
  utána kerül a registrybe. Konténerként fut, verzióra és digestre pinelve.
- **Syft SBOM, SPDX formátumban**, a *feltöltött digestről*, így pontosan azt írja le, ami fut.
- **Debian trixie slim, biztonsági frissítésekkel, pip nélkül**: mérés alapján 19 érintett
  csomagról 0 javítható HIGH/CRITICAL lett (docs/security.md).

## Tudatosan kihagyva (a feladat nem kéri)
Image-aláírás (cosign), SLSA provenance, második SBOM-formátum, SARIF-feltöltés. Az első
változatban ezek megvoltak, de a minimális terjedelem miatt kikerültek.

## Következmény
A buildkori `apt-get upgrade` miatt két build ugyanarról a commitról eltérhet, ezért az
artifactot a digest azonosítja, és a kiadás nem épít újra.
