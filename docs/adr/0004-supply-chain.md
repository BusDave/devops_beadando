# ADR 0004 – Ellátási lánc: GHCR, Trivy-kapu publikálás előtt, Syft SBOM, keyless cosign

**Állapot:** elfogadva · 2026-12-13

## Kontextus
Követelmény az artifactkezelés, biztonsági vizsgálat, SBOM és titokkezelés. Egy főre méretezett
rendszer, ezért külső fizetős szolgáltatás és saját üzemeltetésű infrastruktúra nem jön szóba.

## Döntések és indoklás
- **GHCR** registry: ingyenes publikus repóhoz, a `GITHUB_TOKEN`-nel tud pusholni (nincs külön
  tárolt registry-jelszó), a csomag a repóhoz kapcsolódik. Alternatíva: Docker Hub (külön fiók és
  token kellene, pull rate limit).
- **Trivy**: egy eszköz vizsgálja az OS-csomagokat és a `uv.lock`-ot is, SARIF-ot ad a GitHubnak.
  Konténerként fut, verzióra és digestre pinelve – nem harmadik féltől származó Actionként
  (kisebb ellátásilánc-kockázat). Alternatívák: Grype (hasonló), Snyk (fiók/token kell).
- **Kapu a publikálás előtt**: az image először csak helyben épül, szkennelés után pushol.
  Így a registrybe soha nem kerül ismerten javítható súlyos hibás image.
- **Syft SBOM** SPDX (szabvány, cosign attestációhoz) és CycloneDX (sok eszköz ezt olvassa)
  formátumban, a *feltöltött digestről* – az SBOM pontosan azt írja le, ami fut.
- **cosign keyless**: nincs privát kulcs, amit tárolni/rotálni kellene; az aláírás a workflow
  identitásához kötött. Alternatíva: kulcspáros cosign (kulcskezelési teher), Notation.
- **Debian trixie slim + biztonsági frissítések + pip eltávolítása** a bookworm helyett:
  mérés alapján 19 érintett csomag → 0 javítható HIGH/CRITICAL (ld. docs/security.md).
  Alternatíva: distroless/Chainguard – kevesebb CVE, de Python-verzió és ingyenes tag-pinelés
  korlátok, és nincs shell a hibakereséshez.

## Következmények
- A buildkori `apt-get upgrade` miatt két build ugyanarról a commitról eltérhet OS-csomagokban;
  ezért a digest – nem a commit – azonosítja az artifactot.
- A multi-arch (QEMU) build lassabb (~ néhány perc); a GHA cache csökkenti.
