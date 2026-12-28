# Home Control API

A desktop és a későbbi kliensek közös HTTP API-ja. A szolgáltatás állapotmentes. A Media végzi a keresést és a letöltések kezelését, a Monitor olvassa a Jetson adatait.

## Helyi fejlesztés

Python 3.11 vagy újabb szükséges, a tesztelt verzió 3.12. A repó gyökeréből futtasd PowerShellben.

```powershell
python -m venv .venv
.venv/Scripts/python.exe -m pip install -r requirements.txt
.venv/Scripts/python.exe -m unittest
$env:HC_API_TOKEN = .venv/Scripts/python.exe -c "import secrets;print(secrets.token_hex(32))"
$env:HC_MEDIA_TOKEN = .venv/Scripts/python.exe -c "import secrets;print(secrets.token_hex(32))"
.venv/Scripts/python.exe -m uvicorn main:create_app --factory --host 127.0.0.1 --port 8780 --no-access-log
```

A generált fejlesztői kulcsokkal önállóan elindul a szerver. Az élő Media kapcsolathoz a második kulcsnak egyeznie kell a Media beállításával. A két kulcs különböző, 32–256 nyomtatható ASCII karakterből állhat szóköz nélkül. Csak az elsőt add a kliensnek. A token közös vezérlési jogosultságot ad, felhasználónkénti szerepkörök még nincsenek.

## HTTP szerződés

A szerver csak helyben figyeljen. Távolról SSH-alagúton keresztül használd. Publikus a GET /health/live és a GET /api/v1/openapi.json. Minden más kéréshez szükséges az `Authorization: Bearer <HC_API_TOKEN>` fejléc. A kézi feltöltés kivételével a POST törzse JSON, legfeljebb 4096 bájt, Content-Length fejléccel.

| Metódus | Útvonal | Eredmény vagy kérés |
| --- | --- | --- |
| GET | /health/live | Az API fut |
| GET | /health/ready | A Media targets és a Monitor status válasza érvényes. Részleges kieséskor 503 és szolgáltatásonkénti állapot |
| GET | /api/v1/monitor/status | CPU, memória, tárhely, szolgáltatások |
| POST | /api/v1/media/jellyfin | [Profil, médiatár és tévés vezérlés](https://github.com/MayerAttila/home-control-media/tree/main/jellyfin) |
| GET | /api/v1/media/video/{item} | Videofolyam, Range támogatással |
| POST | /api/v1/media/catalog | Filmek, sorozatok, szűrők, adatlapok és premierek. [Katalógus](https://github.com/MayerAttila/home-control-media/tree/main/catalog) |
| GET | /api/v1/media/transfers | Teljes qBittorrent-lista, a kézi feltöltésekkel együtt |
| POST | /api/v1/media/uploads/{folder} | movies vagy series, nyers torrentfájl, application/octet-stream, legfeljebb 10 MiB, Content-Length kötelező |
| POST | /api/v1/media/transfers/control | id és action (start vagy stop) a teljes listához |
| GET | /api/v1/media/targets | Lemez és célmappák |
| GET | /api/v1/media/downloads | Feladatok és állapotok |
| POST | /api/v1/media/releases/search | `{"id":"movie:42","title":"Példa","year":"2020"}` vagy `{"id":"tv:42","title":"Példa","season":1,"episode":2}`. Évadcsomaghoz hagyd el az epizódot. |
| POST | /api/v1/media/downloads | `{"releaseId":"<találat>","targetId":"movies"}` vagy series cél |
| POST | /api/v1/media/control | `{"id":"<40 jegyű hex azonosító>","action":"stop"}`. További műveletek start és refresh. |

A hibaválasz mezői az error.code, error.message és error.service. A kliens hitelesítési hibája 401, a hibás bemenet 413 vagy 422, az üzleti ütközés 409, a hibás belső válasz 502, a kiesés 503, az időtúllépés 504. Bizonytalan indításnál előbb ellenőrizd a feladatlistát. Az API nem küld újra műveletet. A readiness a két szolgáltatás elérését igazolja, nem teszteli a külső fiókokat.

Belső címek a Jetsonon: Media 127.0.0.1:8787, Monitor 127.0.0.1:8765, opcionális Media katalógus 127.0.0.1:8789. A katalógus külön tesztelhető a POST /api/v1/media/catalog útvonalon a `{"feed":"trending"}` törzzsel. Nem része a readiness ellenőrzésnek. Az API nem továbbítja a klienskulcsot. A [parent telepítési útmutató](https://github.com/MayerAttila/home-control/tree/main/infrastructure/jetson-api) tartalmazza a systemd indítást és a teljes HTTP-próbát.

A Jellyfin végpontjai a Bearer kulcs mellett X-HC-Client fejlécet igényelnek. Ez egy kliensenként egyszer generált véletlen 32 bájtos titok, 64 kisbetűs hex karakterrel. Ne naplózd és ne add át másik kliensnek. A Jellyfin belső modulja a 127.0.0.1:8790 címen fut, opcionális, a readiness nem ellenőrzi. Az API a videót folyamatosan továbbítja. A GET kéréshez az audio, source és ticks paramétereket engedi át.
