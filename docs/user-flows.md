# Felhasználói folyamatok

Minden folyamatot automatizált teszt igazol (`tests/integration/test_flows.py`), a CI-ban fut.
Az 1. folyamatot ezen felül a futó konténereken a `scripts/smoke-test.sh` is ellenőrzi.

## 1. Riasztás: esemény → szabály → kézbesítés (boldog út)

1. Az operátor regisztrál egy eszközt (`POST /devices`) → egyszer látható `api_key`.
2. Felvesz egy célpontot (`POST /targets`) és egy szabályt (`POST /rules`),
   opcionálisan előbb kipróbálja (`POST /rules/test`).
3. Az eszköz mérést küld (`POST /events`) → `202 Accepted`.
4. A worker kiértékeli, a szabály illeszkedik → aláírt webhook a célpontra → `succeeded`.

Teszt: `test_flow_1_event_matches_rule_and_is_delivered` · smoke: `make smoke`

## 2. Nyomon követés: mi történt egy eseménnyel?

1. `GET /devices/{id}/events` – feldolgozva-e, hány szabály illeszkedett.
2. `GET /deliveries?event_id=…` / `?rule_id=…` / `?status=dead`.
3. `GET /deliveries/{id}` – a kiküldött törzs és **minden próbálkozás** (státuszkód, hiba, idő, worker).

Teszt: `test_flow_2_operator_inspects_history`

## 3. Hiba és helyreállítás: a célpont elérhetetlen

1. A célpont 503-at ad / nem elérhető → a kézbesítés `retrying`, exponenciális backoff.
2. Ha a próbálkozások elfogynak → `dead` (dead-letter). Az esemény és a törzs megmarad.
3. Az operátor észleli (metrika / `?status=dead`), a célpont megjavul.
4. `POST /deliveries/replay` (vagy egyenként) → újra sorba kerül → `succeeded`, **pontosan egyszer**
   érkezik meg a fogadóhoz. Sikeres kézbesítés nem küldhető újra (409) – nincs véletlen duplikáció.

Teszt: `test_flow_3_target_outage_dead_letter_and_replay`

### További hiba-útvonalak (tesztelve)

| Helyzet | Viselkedés | Teszt |
|---|---|---|
| Worker nem fut, események jönnek | az API fogad, később minden feldolgozódik | `test_events_accepted_while_worker_is_down_are_processed_later` |
| Worker meghal kézbesítés közben | lease lejár → másik worker átveszi; a késő eredmény nem írja felül | `test_crashed_worker_lease_is_taken_over` |
| Végleges hiba (401 rossz aláírás) | azonnal `dead`, nincs felesleges retry | `test_permanent_error_goes_straight_to_dead` |
| Kapcsolódási hiba | `retrying`, hibaüzenet naplózva | `test_unreachable_target_is_retried` |
| Célpont karbantartás alatt | letiltva a kézbesítések várnak, nem vesznek el | `test_disabled_target_pauses_deliveries_without_losing_them` |
| Riasztás-zápor | cooldown eszközönként elnyomja az ismétlést | `test_cooldown_*` |

## Kipróbálás kézzel (Compose)

```bash
TOKEN="authorization: Bearer local-dev-admin-token"; J='content-type: application/json'

# 1. eszköz regisztrálása – az api_key csak egyszer látszik
curl -s -XPOST localhost:8000/api/v1/devices -H "$TOKEN" -H "$J" -d '{"name":"greenhouse-1"}'

# 2. célpont (webhook) – a signing_secret csak egyszer látszik
curl -s -XPOST localhost:8000/api/v1/targets -H "$TOKEN" -H "$J" \
  -d '{"name":"ops","url":"http://mock-receiver:8080/hook","signing_secret":"local-dev-signing-secret"}'

# 3. szabály (előtte kipróbálható: POST /api/v1/rules/test)
curl -s -XPOST localhost:8000/api/v1/rules -H "$TOKEN" -H "$J" -d '{
  "name":"too-hot", "target_id":"<target id>", "cooldown_seconds":60,
  "condition":"temperature > 30 and not irrigation_on",
  "message_template":"{{ device.name }}: {{ temperature }} °C"}'

# 4. az eszköz eseményt küld
curl -s -XPOST localhost:8000/api/v1/events -H "x-device-key: <api_key>" -H "$J" \
  -d '{"temperature": 35.2, "irrigation_on": false}'

# 5. mi történt vele?
curl -s "localhost:8000/api/v1/deliveries?status=dead" -H "$TOKEN"
curl -s -XPOST localhost:8000/api/v1/deliveries/replay -H "$TOKEN"   # dead → újra
```

### Szabálynyelv

`==  !=  <  <=  >  >=`, `and / or / not`, zárójelek, számok, `"szöveg"`, `true/false/null`,
beágyazott mezők: `battery.level < 15`. Hiányzó mezővel minden összehasonlítás hamis;
eltérő típusok rendezése hamis (nem hiba). Nincs `eval`: saját tokenizáló + parser
([engine.py](../src/sensorhub/rules/engine.py)).

### Aláírás ellenőrzése a fogadó oldalon

```python
expected = "sha256=" + hmac.new(secret, f"{timestamp}.".encode() + raw_body, sha256).hexdigest()
hmac.compare_digest(expected, request.headers["X-Sensorhub-Signature"])
# timestamp = X-Sensorhub-Timestamp; idempotencia kulcs: X-Sensorhub-Delivery
```
