# Asterix Mega Madness (PC) – `.sfp` pályafájl formátum

Visszafejtve a `data/Catapu/bana.sfp` (katapultverseny) alapján. A játék PS1-es port:
16 bites egész koordináták, BGR555 textúrák, Gouraud-árnyalt (csúcsszínes) poligonok.
Minden érték little-endian.

A játék fixen a `data\catapu\bana.sfp`, `data.cp`, `gate.dat`, `var.asc` fájlokat tölti be
(`data\%s\...`, ahol `%s` a minijáték mappája).

## Fájlszerkezet

| Offset | Tartalom |
|---|---|
| `0x00` | `u32` fájlméret, `u32` 1, `u32`, `u32`, majd 2001-es időbélyeg és néhány ismeretlen mező |
| `0x30` | **Textúralapok**: N × 256×256 pixel, 16 bit/pixel (BGR555, `0x0000` = átlátszó, bit15 = PS1 STP). Catapu: 11 lap |
| lapok után | kevés nullás kitöltés, majd **anyagnév-tábla**: `u32 méret`, `u32 ?`, NUL-lal elválasztott nevek (`GROUND1`, `WATER`, `BRO2`, `STAKET2`…) |
| utána | **Textúra-régiók**, 12 bájt/db: `u32 névoffset, u16 lap, u16 index a lapon, u8 x, u8 y, u8 w, u8 h` (Catapu: 142 db) |
| utána | **Geometria-chunk**: `u32 méret a fájl végéig, u32 4, u32 ?, u32 5`, majd egymás után a meshek. A scene-táblában a mesh-offsetek **az első mesh elejéhez** képest relatívak (Catapu: `0x160d38`) |
| geometria után | **Objektumnév-tábla**: `u32 méret, u32 7`, nevek (`GFS_*` = statikus pályaelem, `GFX_*` = modell/effekt, `NUL_*` = csatlakozópont) |
| utána | **Scene-csomópontok**, 48 bájt/db (Catapu: 127 db), lásd lent |
| utána | ~62 KB még nem azonosított adat (valószínűleg a `GFS_PHYSIC1` fizikai/talajtípus-rács vagy animációk) |

## Statikus mesh (fejléc `01 nn 00 08`)

```
+0x00 u8 1, u8 csúcsszám (csonkított), u8 0, u8 8
+0x04 u32 nv        csúcsok száma
+0x08 u32 nuv       UV-bejegyzések száma
+0x0C u32 off_end   a primitívcsoport-leíró offsetje
+0x10 u32 off_uv    = 0x38 + nv*8
+0x18 u32 0x38      csúcsok offsetje
+0x28 ffffffff …
+0x38 csúcsok: nv × { i16 x, i16 y, i16 z, u8 pad, u8 index }   (+y = lefelé)
off_uv: UV-bejegyzések, 16 bájt: { u16 textúralap, u16 flag, 4×(u8 u, u8 v), u16 ?, u16 0x8000 }
off_end: 12 bájt (befoglaló adatok?), u32 → { u16 csoportszám, u16 flag, u32 → csoportlista }
csoportlista: 8 bájt/csoport { u8 típus, u8 al-típus, u8 flag, u8 darabszám, u32 offset }
```

A csúcs- és UV-hivatkozások **bájtoffsetek**: a csúcsindex = érték / 8, az UV-index = érték / 16.

Primitívtípusok:

| Típus | Méret | Felépítés |
|---|---|---|
| 3 – textúrázott háromszög | 24 B | `u16 flag, u16 v0, v1, v2, 3× RGBA csúcsszín, u16 uv, u16 0` |
| 7 – textúrázott négyszög | 28 B | `u16 flag, u16 v0, v1, v2, 4× RGBA csúcsszín, u16 v3, u16 uv` (PS1 sorrend: 0-1-3-2 körbe) |
| 5 – ütközési háromszög | 28 B | `u8 0, u8 flag (0x14), u16 v0, v1, v2, 12 B szomszéd-hivatkozás, u32 ?` (csak a `GFS_PHYSIC1` meshben) |

A csúcsszín `0x80` = semleges (1.0) fényerő.

A karaktermodellek (Asterix, Obelix stb.) a `01 nn mm 09` fejlécű, u16 mezős változatot
használják, csonttal/normállal; ezek még nincsenek dekódolva (pályához nem kellenek).

## Scene-csomópont (48 bájt)

```
u32 kind      7 = statikus pályaelem (GFS_), 0x23/0x20023 = modell (GFX_), 0x24 = NUL csatlakozópont, 1 = csoport
u32 mesh      mesh-offset a geometria-bázishoz képest (0xffffffff = nincs)
i32 x, y, z   pozíció (ugyanabban a mértékegységben, mint a csúcsok)
i32 rx,ry,rz  forgatás (4096 = 360°?); a pályaelemeknél mind 0
u32 4096      skála (1.0 fixpontosan)
u32 a, u32 névoffset, u32 b   (a/b: méret, illetve szülő/flag; még nincs pontosan azonosítva)
```

A pálya `GFS_*` elemei: `GROUND1–7` (az út és a talaj), `ENV1–10` (környezet), `BRIDGE`,
`WATER3–8`, `YTERFLODFARAV*` (folyó), `KULLIS1–4` és `YTRE1–4` (háttér, szegély), `START`,
`STOP1–2`, `PHYSIC1` (ütközési mesh).

## Kapcsolódó fájlok (még nincs visszafejtve)

- `data.cp` (233 B): első bájt 8, utána i32 koordináták; valószínűleg a gépi ellenfelek nyomvonala vagy a tárgyak lerakóhelyei.
- `gate.dat` (3905 B): `u32 61`, majd 61 × ~64 bájtos kapu (köridő/irány ellenőrzés).
- `var.asc`: szöveges szabálybeállítások, szabadon szerkeszthető.

## Eszközök

- `sfp.py` – olvasó könyvtár
- `sfp2obj.py <bana.sfp> <mappa>` – OBJ + MTL + textúralapok (PNG) + felülnézeti előkép exportálása. Blenderben importálható (Y fel, 1 egység = 100 játékegység).
