# ADR 0001 – Python + FastAPI, egy image több szereppel

**Állapot:** elfogadva · 2026-12-13

## Kontextus
Egy fős projekt; a pontszám nagy része az üzemeltetési folyamaton múlik, ezért olyan stack kell,
amiben az alkalmazás gyorsan, jól tesztelhetően elkészül.

## Döntés
- Python 3.13, FastAPI (automatikus OpenAPI), SQLAlchemy 2 + psycopg 3, Alembic.
- Függőségkezelés: `uv` + `uv.lock` → bitre azonos függőségek helyben, CI-ban és image-ben.
- **Egy** konténer image; a szerepet a parancs választja ki (api / worker / migrate / simulator /
  mock-receiver). Egy artifactot kell buildelni, szkennelni, aláírni és környezetek között előléptetni.

## Mérlegelt alternatívák
- **Go**: kisebb image, kevesebb CVE – de lassabb fejlesztés; a tesztelhetőség itt fontosabb.
- **Node/TS**: nagy npm függőségfa → zajos SBOM / sérülékenység-riport.
- Külön image szerepenként: több build/scan/aláírás, verzió-elcsúszás veszélye, nincs valódi előny.

## Következmények
- A runtime image ~240 MB (python:slim alap). Elfogadható; az alap image digestre pinelve.
- A mock fogadó és a szimulátor benne van a prod image-ben (kicsik); prod-ban nem futnak.
