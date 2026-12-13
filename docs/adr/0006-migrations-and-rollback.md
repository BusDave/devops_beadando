# ADR 0006 – Expand/contract migrációk, visszaállítás Git reverttel

**Állapot:** elfogadva · 2026-12-13

## Kontextus
Egy kiadás visszaállításakor a kód visszaáll, az adatbázis viszont nem (adatvesztés nélkül nem
lehet automatikusan downgrade-elni). A régi kódnak tehát működnie kell az újabb sémán.

## Döntés
1. **Expand/contract**: egy kiadás csak *bővíthet* (új tábla, új nullable oszlop, új index).
   Oszlop/tábla törlése vagy átnevezése („contract”) csak egy *későbbi* kiadásban jöhet,
   amikor már egyik futó vagy visszaállítható verzió sem használja.
   Példa: `0002_per_device_cooldown` új táblát ad, a régi `rules.last_fired_at` megmaradt.
2. **Visszaállítás-biztos migráció**: `python -m sensorhub.migrate` (API initContainer)
   - séma régebbi → `upgrade head`;
   - séma naprakész → nem csinál semmit;
   - **séma újabb, mint amit a kiadás ismer** (= visszaállítás történt) → kihagyja,
     nem bukik el, nem downgrade-el. Tesztek: `test_migrate_entrypoint_*`.
3. **Minden migrációnak van `downgrade`-je** és teszt ellenőrzi az upgrade→downgrade→upgrade
   kört – ez kézi, tudatos adatbázis-visszaállításhoz kell, nem az automatikus rollbackhez.
4. **Kódverzió visszaállítása GitOps-szal**: a prod állapota a `chart/values-prod.yaml`
   digestje. Rollback = a kiadási commit `git revert`-je → az Argo CD az előző digestet
   telepíti. Nincs kézi `kubectl`/`helm rollback`, mert a self-heal azt úgyis visszaírná
   a Gitben lévő állapotra. Lépések: [runbooks/release-and-rollback.md](../runbooks/release-and-rollback.md).

## Következmények
- A séma „contract” lépései késleltetve kerülnek be (egy kiadással később).
- A rollback ideje ≈ Argo CD észlelés (≤ 60 s) + rolling update; adatbázis-művelet nincs benne.
