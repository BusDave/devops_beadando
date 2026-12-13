# Architektúra

## Áttekintés

```
 szenzorok / szimulátor ──POST /api/v1/events (X-Device-Key)──▶ ┌──────────┐
                                                               │   API    │──┐
 operátor ──REST (Bearer admin token): eszközök, szabályok,───▶ │ FastAPI  │  │ INSERT event
            célpontok, kézbesítések, replay                     └──────────┘  ▼
                                                                       ┌─────────────┐
                                                                       │ PostgreSQL  │
                                                                       │ adatok +    │
                                                                       │ feladatsor  │
                                                                       └─────────────┘
                                                                         ▲   │ SKIP LOCKED
                                                       ┌──────────────┐  │   ▼
                         webhook / Discord ◀──HTTPS── │   Worker(ek) │──┘
                         (HMAC-aláírt)                │ 1. kiértékel │
                                                      │ 2. kézbesít  │
                                                      └──────────────┘
```

| Komponens | Feladat | Skálázás |
|---|---|---|
| **API** | auth, validálás, esemény tárolása (202), menedzsment REST | állapotmentes, N replika |
| **Worker** | 1) feldolgozatlan események × szabályok → kézbesítések, 2) kézbesítés retry/backoff-fal | N replika, sorzárakkal koordinálnak |
| **PostgreSQL** | minden tartós állapot, a sor is | egy példány (egy főre méretezve) |

## Adatfolyam és garanciák

1. **Ingest**: az esemény a 202-es válasz *előtt* commitolódik → elfogadott esemény nem veszhet el,
   akkor sem, ha a worker épp nem fut (teszt: `test_events_accepted_while_worker_is_down...`).
2. **Kiértékelés**: egy kötegnyi esemény + a belőlük keletkező kézbesítések + `processed_at`
   **egy tranzakcióban** íródnak. Összeomláskor rollback → újra feldolgozódnak; nincs „félig kész”.
3. **Kézbesítés**: *lease* alapú (`locked_by`, `locked_until`). A HTTP-hívás tranzakción kívül fut.
   Ha a worker meghal, a lease lejár, másik worker átveszi
   (teszt: `test_crashed_worker_lease_is_taken_over`). Ezért a szemantika **at-least-once**;
   a fogadók az `X-Sensorhub-Delivery` azonosítóra deduplikálnak (a mock fogadó így tesz).
4. **Hibakezelés**: 5xx / 408 / 429 / timeout / kapcsolódási hiba → exponenciális backoff ±20% jitterrel
   (`Retry-After` figyelembevételével); egyéb 4xx (pl. rossz aláírás) → azonnal `dead`, mert az
   újrapróbálás nem segít. `dead` → operátori `replay` (egyedi vagy tömeges).
5. **Szüneteltetés**: letiltott célpont kézbesítései `pending`-ben várnak, nem vesznek el.

## Kézbesítés állapotgépe

```
pending ──claim──▶ in_progress ──2xx──────────────────────▶ succeeded
   ▲                  │  │
   │                  │  └─újrapróbálható hiba─▶ retrying ──backoff──▶ (claim)
   │                  └─végleges hiba / elfogyott a próbálkozás──▶ dead
   └──────────────────────────────── replay ◀───────────────────────────┘
```

## Adatmodell

`devices` (kulcs SHA-256 hash-e) · `targets` (URL, aláíró titok) · `rules` (feltétel, sablon,
cooldown) · `rule_cooldowns` (utolsó riasztás szabály+eszköz szerint) · `events` (JSONB payload)
· `deliveries` (állapot, lease, következő próba ideje) · `delivery_attempts` (minden próbálkozás
naplója: státuszkód, hiba, időtartam, worker).

## Biztonság

- Admin végpontok: Bearer token (egy operátor; `hmac.compare_digest`).
- Eszközkulcs és aláíró titok **egyszer** látszik; az eszközkulcsból csak hash tárolódik; kulcsrotáció.
- Kimenő kérések HMAC-SHA256 aláírással, időbélyeggel (replay elleni védelem a fogadónál).
- Szabályok: nincs `eval`, saját parser hossz- és mélységkorláttal; payload méretkorlát (16 KiB).
- Konténer: nem-root (UID 10001), nincs fordító a runtime image-ben.
- **Ismert korlát**: a célpont URL-t az admin adja meg, így elvben belső címre is mutathat (SSRF).
  Egy operátoros rendszerben elfogadott; több bérlős változatban allowlist kellene.

## Megfigyelhetőség

SLO-k, riasztások, dashboard: [observability.md](observability.md).

- Metrikák: HTTP kérésszám/késleltetés route szerint, elfogadott/elutasított események,
  szabálytalálatok (fired / suppressed), kézbesítési próbák eredmény szerint,
  **esemény→kézbesítés végponttól végpontig késleltetés** (SLI), sormélység, legrégebbi
  várakozó elem kora, lease-átvételek száma, `sensorhub_build_info{version}`.
- Naplók: soronként egy JSON objektum, `request_id` / `delivery_id` / `event_id` mezőkkel.
- Health: API `/healthz` (él-e) és `/readyz` (eléri-e a DB-t); worker `/healthz` (nem akadt-e el a ciklus).
