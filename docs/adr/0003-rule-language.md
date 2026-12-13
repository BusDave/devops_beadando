# ADR 0003 – Saját, biztonságos szabálynyelv

**Állapot:** elfogadva · 2026-12-13

## Kontextus
A felhasználó feltételeket ad meg (`temperature > 30 and not irrigation_on`). Ezeket a worker
minden eseményre kiértékeli.

## Döntés
Saját tokenizáló + rekurzív leszálló parser → AST → kiértékelő (~250 sor), `eval` nélkül.
A feltétel mentéskor validálódik (422 pozícióval jelölt hibaüzenettel), a lefordított AST cache-elt.

## Mérlegelt alternatívák
- `eval` / `simpleeval`: távoli kódfuttatás kockázata, ill. nehezen korlátozható.
- JSONLogic / CEL: jó, de JSON-ban írt feltétel kényelmetlen; CEL-hez nehéz natív függőség.
- JSONata/JMESPath: lekérdezőnyelv, nem feltételnyelv.

## Szemantikai döntések (unit tesztekkel rögzítve)
- Hiányzó mező → minden összehasonlítás hamis (a `!=` is) – hiányos mérés ne riasszon.
- Eltérő típusok rendezése hamis, nem kivétel – egy hibás payload nem állíthatja le a workert.
- `bool` nem szám (`true == 1` hamis).
- Korlátok: 500 karakter, 20 zárójelszint.
