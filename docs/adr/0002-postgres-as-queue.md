# ADR 0002 – A feladatsor PostgreSQL-ben (SKIP LOCKED + lease), nem Redis/RabbitMQ

**Állapot:** elfogadva · 2026-12-13

## Kontextus
Az eseményeket aszinkron kell kiértékelni és megbízhatóan kézbesíteni. Elvárás, hogy elfogadott
esemény ne vesszen el, és hogy a helyreállítás (backup/restore) egyszerű legyen.

## Döntés
A sor maga a `events` (`processed_at IS NULL`) és a `deliveries` tábla. A workerek
`SELECT … FOR UPDATE SKIP LOCKED`-del vesznek ki elemeket; a kézbesítés lease-szel
(`locked_by`, `locked_until`) történik.

## Indoklás
- **Tranzakciós konzisztencia**: esemény + kézbesítések + feldolgozott jelölés egy tranzakcióban;
  külső brokernél „dual write” probléma lenne (DB-be írtunk, a brokerbe nem, vagy fordítva).
- **Egy komponenssel kevesebb**: 8 GB RAM-os fejlesztői gép, kevesebb üzemeltetni való.
- **Egy backup mindent visz**: az adatok és a sor állapota együtt állítható vissza.
- A sor állapota SQL-lel lekérdezhető → átlátható operátori API (`/deliveries?status=dead`).

## Kompromisszumok
- Áteresztőképesség: néhány száz–ezer esemény/mp-ig elég; e fölött dedikált broker kellene.
- Polling (alapból 1 mp) → átlagosan ~0,5 mp extra késleltetés; az SLO (30 mp) bőven fedezi.
  Később `LISTEN/NOTIFY`-jal csökkenthető.
- At-least-once kézbesítés: a fogadóknak idempotensnek kell lenniük (`X-Sensorhub-Delivery`).
