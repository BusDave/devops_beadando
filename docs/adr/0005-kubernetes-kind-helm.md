# ADR 0005 – Kubernetes: kind + Helm, környezetenkénti values, titkok a Giten kívül

**Állapot:** elfogadva · 2026-12-13

## Kontextus
Deklaratív telepítés, elkülönített környezetek (dev / prod), verzióváltás és visszaállítás
kell, egy 8 GB RAM-os laptopon is futtatható módon. A kurzus (c3, c4) kind-ot, Helmet és
Argo CD-t használt.

## Döntések
- **kind** (`kind.yaml`, digestre pinelt node image): a kurzus eszköze. Mérve: egy node,
  mindkét környezet futó alkalmazással **~1,2 GB** RAM.
  *Kipróbált és elvetett:* k3d – kisebb lett volna, de új eszköz, és a k3s ServiceLB
  kikapcsolása miatt az ingress elérhetetlen lett; a kurzus eszközénél maradtunk.
- **Helm chart** (`chart/`): egy chart, a környezetek közti különbség csak a
  `values-dev.yaml` / `values-prod.yaml` (példányszám, PDB, naplózási szint, tárhely,
  forgalom, **image digest**). Ugyanez a minta, mint a c4-ben.
  *Alternatíva:* Kustomize – az első változat azzal készült, de a Helm ismert a kurzusból.
- **Két namespace egy klaszterben** (`sensorhub-dev`, `sensorhub-prod`), mindkettő
  „restricted” Pod Security szinttel; saját adatbázis, titkok, konfiguráció környezetenként.
- **Az artifactot digest azonosítja** (`image.digest`), nem mozgó tag. Promóció = a dev-ben
  bevált digest átmásolása a prod values-ba; környezetváltáskor nincs újraépítés.
- **Titkok a Giten kívül**: a `scripts/bootstrap.sh` klaszterenként véletlen értékeket
  generál (`openssl rand`), meglévőt sosem ír felül. A chart csak a Secret *nevére* hivatkozik.
  *Indoklás:* tiszta környezetben (az értékelő gépén, CI-ban) is működik, senki kulcsa nem kell.
  *Alternatívák:* Sealed Secrets / SOPS – a titok is deklaratív lenne a Gitben, de a
  visszafejtő kulcs klaszterhez kötött, így egy új klaszterben kulcsátvitel vagy újratitkosítás
  kellene; ezt egy fős, helyi projektben nem éri meg. (Sealed Secrets ki volt próbálva, működött.)
- **Elérés `kubectl port-forward`-dal**, ingress controller nélkül: eggyel kevesebb komponens.
- **Migráció initContainerben** (`python -m sensorhub.migrate`): idempotens, advisory lockkal
  sorosítva több replika esetén, és visszaálláskor nem bukik el (ADR 0006).

## Megbízhatósági beállítások
Erőforrás-kérések és -limitek minden konténeren · startup/liveness/readiness probe-ok
(a readiness az adatbázist is nézi) · `maxUnavailable: 0` rolling update · prod-ban 2 replika
és PodDisruptionBudget · NetworkPolicy: az adatbázist csak az app komponensek érik el ·
nem-root, read-only root fájlrendszer, minden capability eldobva · `enableServiceLinks: false`.

## Bizonyíték
`make chart-check` (helm lint + kubeconform), és a CI `k8s` jobja minden main pushnál friss
kind-klaszterbe telepíti az épp publikált digestet, majd lefuttatja az 1. folyamatot.
