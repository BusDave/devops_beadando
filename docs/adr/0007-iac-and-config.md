# ADR 0007 – IaC és konfigurációkezelés: OpenTofu + bootstrap script + Argo CD

**Állapot:** elfogadva · 2026-12-13

## Kontextus
Minden környezetnek kódból, kézi lépés nélkül kell előállnia, egy tiszta gépen is.
A kurzus OpenTofut (infrastruktúra) és Ansible-t (gépek konfigurálása) használt.

## Döntés: három réteg, mindegyik a saját eszközével
| Réteg | Eszköz | Mit kezel |
|---|---|---|
| Infrastruktúra | **OpenTofu** (`infra/`, `tehcyx/kind` provider, pinelt verzió + lock fájl) | a kind klaszter |
| Egyszeri klaszter-konfiguráció | **`scripts/bootstrap.sh`** (idempotens) | namespace-ek, generált titkok, Argo CD telepítése |
| Minden más a klaszterben | **Argo CD** a Gitből (`gitops/`, `chart/`, `observability/`) | alkalmazás, környezetek, monitoring |

## Miért nincs Ansible
Az Ansible gépeket (SSH-n elérhető hostokat) konfigurál. Itt nincs ilyen: egyetlen helyi
klaszter van, amelyben a konfigurációt az Argo CD deklaratívan és folyamatosan érvényesíti.
Az Ansible által adott képességeket így teljesítjük:
- **idempotencia:** a `bootstrap.sh` csak a hiányzó elemeket hozza létre (a titkot sosem írja
  felül); a `tofu plan` második futásra „No changes”;
- **eltérés kezelése (drift):** az Argo CD self-heal visszaállítja a kézi módosítást (1 s);
- **ugyanaz minden környezetben:** a CI ugyanazzal az `infra/` + `bootstrap.sh` párossal épít
  tiszta klasztert, mint a helyi `make cluster-up`.

## Következmények
- A tofu state helyi fájl (egy fejlesztő, egy gép); a provider kubeconfigja és a state
  gitignore-olt, mert a klaszter admin kulcsát tartalmazzák.
- A klaszter teljes elvesztése után ~6 perc alatt minden helyreáll ([runbook](../runbooks/recovery.md)).
