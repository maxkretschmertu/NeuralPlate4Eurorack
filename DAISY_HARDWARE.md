# NeuralPlate auf dem Daisy Seed: Hardware-Notizen

Stand: 2026-12-02. Firmware: Nachbarordner [NeuralPlateDaisy](../NeuralPlateDaisy/). Varianten: Potis (`make`), nur Button (`make KNOBS=0`), PLATEBERT-Panel (`make PANEL=1`). Studio zum Ausprobieren: [plate_studio.py](plate_studio.py).

## Stand

| Thema | Status |
|---|---|
| Firmware (128 Modi) | lief auf dem Seed: CPU im Mittel 69 %, max. 71 %, NN-Update 16,2 ms |
| Button und Ton | auf Hardware noch nicht bestätigt |
| Trigger an D1 | gebaut, **noch nicht geflasht**, nicht auf Hardware getestet |
| CV-Schaltung | berechnet, nicht aufgebaut; Firmware (`KNOBS=0`) liest noch keine CVs |
| Trill Square | nur Konzept, nicht in der Firmware |
| Fusion-Skript | geschrieben, noch nicht in Fusion ausgeführt |
| z-Ebenen-Limiter (1 Block Look-ahead) | in allen Varianten und im Studio; Tests ohne Clipping, einzelner Anschlag unverändert |
| Panel-Firmware (`PANEL=1`) | baut, Logik auf dem Mac getestet, **nicht auf Hardware** |

256 Modi bräuchten hochgerechnet rund 140 % CPU, etwa 150 Modi wären mit wenig Reserve denkbar.

## Pinbelegung

| Funktion | Seed | Pin |
|---|---|---|
| Trigger (über Transistor) | D1 | 2 |
| Button (gegen DGND, Pull-up intern) | D2 | 3 |
| Trill SCL / SDA | D11 / D12 | 12 / 13 |
| Audio aus L / R (Line-Pegel) | | 18 / 19 |
| AGND (mit DGND verbinden) | | 20 |
| 3V3 analog, Ausgang | 3V3_A | 21 |
| CV | A0 | 22 |
| 3V3 digital, Ausgang | 3V3_D | 38 |
| Versorgung 4–17 V | VIN | 39 |
| DGND | | 40 |

## Spannungsgrenzen

| Pin | Maximum |
|---|---|
| VIN (39) | 4–17 V DC, gut sind 9–12 V |
| D- und A-Pins | 0 bis 3,3 V, nie negativ |
| 3V3 (21, 38) | nichts einspeisen, nur kleine Lasten, nicht kurzschließen |
| Audio aus (18, 19) | nichts einspeisen |
| Audio ein (16, 17) | wechselspannungsgekoppelt, 30 kΩ, absolut max. ±1,8 V (3,6 Vpp) |
| Audio aus (18, 19) | 1 Vrms = 0 dBFS (ca. 2,8 Vpp), 100 Ω |

Eurorack-Gate und -CV nie direkt an den Seed. Pins 24, 25, 28, 29, 30 vertragen nur 3,3 V (nicht 5-V-tolerant). Werte geprüft gegen das Daisy-Seed-Datenblatt v1.0.5 (Electro-Smith).

Im Seed: 3V3_D kommt aus einem Schaltregler (TPS62170), 3V3_A aus einem LDO (LP2985, max. 150 mA). AGND und DGND sind auf dem Seed **nicht** verbunden (0-Ω-Brücke unbestückt), also extern verbinden. Die I/O-Platine macht das.

## Stromversorgung ohne USB

```
Eurorack +12 V ──[1N5817 ▶|]──┬── VIN  (Pin 39)
                              │+
                            [10–47 µF, mind. 25 V]
                              │−
Eurorack GND ─────────────────┴── DGND (Pin 40) ── AGND (Pin 20)
```

- Ring der Diode Richtung Seed (Verpolschutz). Vor dem Anschließen die Polung messen.
- Rote Ader des Buskabels ist normalerweise −12 V. Diese nie anschließen.
- Auf der +12-V-Schiene grob 200 mA einplanen (nicht gemessen).
- VIN und USB gleichzeitig ist laut Datenblatt erlaubt. Flashen im Rack geht also.

## Trigger-Eingang

```
                                        D1 (Pin 2)
                                         │
                                       [1k]  (optional)
                                         │
                                         C
Buchse Spitze ──[100k]──┬─────┬──────── B   2N3904 (NPN)
                        │     │          E
                     [100k]   ▲ 1N4148   │
                        │     │          │
Buchse Masse ───────────┴─────┴──────────┴── DGND (Pin 40)
```

- Der Transistor zieht D1 bei Trigger auf 0 V, darum `kGateInverted = true`. An der Buchse sind ±12 V in Ordnung.
- Ring der 1N4148 zur Basis. 2N3904, flache Seite vorn, Beine unten: E, B, C (Datenblatt prüfen).
- Trigger mit weniger als 5 ms Abstand werden ignoriert (`kGateLockoutMs`).
- Test vor dem Anschluss an D1: Collector über 10k an Pin 38. Ohne Kabel etwa 3,3 V, bei Gate fast 0 V, bei negativer Spannung etwa 3,3 V.

## CV-Eingang (Pegelanpassung)

Invertierender Op-Amp mit Offset, pro Kanal:

```
                          Rf 33k
                     ┌────/\/\/────┐
                     │   Cf 1 nF   │
                     ├─────||──────┤
CV-Buchse            │             │
 Tip ──/\/\/─────────┴──┤−\        │
      Rin 100k          │  >───────┴──/\/\/──┬──► A0 (Pin 22)
 Sleeve ── GND    ┌─────┤+/            1k    │
                  │                        10 nF
                  │                          │
3V3_A ─/\/\/──────┼────┬──────┐             AGND
        R1        │    │      │
                  └────┤     100 nF
                       R2     │
                       │      │
                      AGND   AGND

Op-Amp: MCP6002 (2 Kanäle) oder MCP6004 (4 Kanäle)
V+ = 3V3_A (Pin 21), V− = AGND (Pin 20), 100 nF direkt am IC
```

| CV-Bereich | Rin | Rf | R1 (nach 3V3) | R2 (nach GND) | Spannung an „+“ |
|---|---|---|---|---|---|
| ±5 V | 100k | 33k | 16,5k (15k + 1,5k) | 10k | 1,24 V |
| 0–10 V | 100k | 33k | 3,3k | 10k | 2,48 V |
| 0–5 V | 150k | 100k | 10k | 15k | 1,98 V |

- ±5 V: −5 V → ≈ 3,3 V, 0 V → ≈ 1,65 V, +5 V → ≈ 0 V am ADC.
- Cf filtert bei Rf = 33k ab etwa 5 kHz, bei Rf = 100k ab etwa 1,6 kHz.
- Widerstände mit 1 %, Schaltkontakt der Buchse auf GND, Eurorack-Masse mit AGND und DGND verbinden.

### Schutz

Der Ausgang bleibt zwischen 0 und 3,3 V, weil der Op-Amp nur mit 3,3 V läuft. Den Op-Amp-Eingang schützt allein Rin (max. 2 mA):

| Eingang | Strom durch 100k (ca.) | Ergebnis |
|---|---|---|
| ±12 V | 0,1 mA | sicher |
| ±24 V | 0,25 mA | sicher |
| ±200 V | 2 mA | Grenzwert, 1/4-W-Widerstand überlastet |

- Rin darf nie fehlen oder überbrückt sein. Die 1k am Ausgang behalten.
- Op-Amp nicht mit ±12 V versorgen. Ein TL072 ist hier ungeeignet.
- Seed aus und CV an: mit Rin unkritisch.
- Vor dem Anschluss an A0 hinter dem 1k messen: immer 0 bis 3,3 V.

### Einfach, ohne Op-Amp (±5 V, zum Ausprobieren)

```
CV ───/\/\/── 100k ──┬──────────┬──► A0
3V3_A ─/\/\/── 68k ──┤        10 nF
AGND ──/\/\/── 200k ─┘          │
                               AGND
```

Ergibt etwa −0,05 bis 3,32 V. Zusätzlich zwei BAT85 als Klemmen nach 3V3_A und AGND. Nicht invertiert.

### Einfach, ohne Op-Amp (0–10 V)

```
CV 0–10 V ──[22k]──┬──────────── A-Pin
                   ├──[10k]───── AGND
                   ├──[BAT85 ▶|]── 3V3_A (Pin 21)
                   └──[|◀ BAT85]── AGND
```

Ringe: einmal zu 3V3_A, einmal zum A-Pin. 10 V werden etwa 3,1 V. Nicht invertiert.

### Firmware (noch nicht eingebaut)

```cpp
float cv = 1.0f - hw.adc.GetFloat(0);   // 0..1, Op-Amp-Variante (invertiert)
float bipolar = cv * 2.0f - 1.0f;       // -1..+1 bei ±5 V
```

## Stückliste CV- und Gate-Eingänge (PLATEBERT)

7 CV-Eingänge (±5 V, invertierender Op-Amp, gemeinsamer Offset-Teiler) und 1 Gate-Eingang.

| Teil | Wert / Typ | Anzahl | Wofür |
|---|---|---|---|
| Klinkenbuchse 3,5 mm mono | Thonkiconn PJ398SM o. ä. | 8 | 7 × CV, 1 × GATE |
| Op-Amp | MCP6004 (4-fach, DIP-14) | 2 | 7 Kanäle, 1 bleibt frei |
| Widerstand Rin | 100 kΩ 1 % | 7 | CV-Eingang, Schutz (nie weglassen) |
| Widerstand Rf | 33 kΩ 1 % | 7 | Verstärkung (−0,33) |
| Widerstand Ausgang | 1 kΩ | 7 | zwischen Op-Amp und ADC |
| Widerstand R1 | 33 kΩ (oder 15 kΩ + 1,5 kΩ) | 1 | Offset-Teiler nach 3V3_A |
| Widerstand R2 | 2 × 10 kΩ in Reihe (bei 15k + 1,5k: 1 × 10 kΩ) | 2 | Offset-Teiler nach AGND |
| Kondensator Cf | 1 nF Keramik (C0G) | 7 | parallel zu Rf |
| Kondensator ADC | 10 nF Keramik | 7 | hinter dem 1 kΩ nach AGND |
| Kondensator Teiler | 100 nF Keramik | 1 | am „+“-Knoten nach AGND |
| Kondensator Abblock | 100 nF Keramik | 2 | direkt an jedem MCP6004 (V+ nach GND) |
| IC-Sockel | DIP-14 | 2 | optional |
| Transistor | 2N3904 (oder BC547/BC548, andere Pinbelegung) | 1 | Gate |
| Widerstand | 100 kΩ | 2 | Gate: Basisvorwiderstand + Basis nach GND |
| Diode | 1N4148 | 1 | Gate: Schutz gegen negative Spannung |
| Widerstand Pull-up | 10 kΩ | 1 | Gate: optional, Collector nach 3V3_D (intern ist schon ein Pull-up aktiv) |

Summe Widerstände: 100 kΩ × 9, 33 kΩ × 8, 1 kΩ × 7, 10 kΩ × 2 (+1 optional).

Offset-Teiler: Es zählt nur R1 : R2 ≈ 1,66. 33k / 20k → 1,245 V, 16,5k / 10k → 1,24 V. 22k / 10k (1,03 V) ist zu wenig: +5 V würde unter 0 V wollen und abgeschnitten.
Summe Kondensatoren: 1 nF × 7, 10 nF × 7, 100 nF × 3.

- Freier Op-Amp im zweiten MCP6004: „+“ an AGND, Ausgang mit „−“ verbinden.
- Schaltkontakt jeder CV-Buchse auf GND: ohne Kabel liegt 0 V an (ADC ≈ 1,65 V).
- Versorgung der Op-Amps nur aus 3V3_A (Pin 21), nicht aus ±12 V.
- Andere CV-Bereiche (0–10 V, 0–5 V): R1/R2/Rf aus der Tabelle oben.

## I/O-Platine (hardware/io_board)

2-lagige THT-Platine 76 × 106 mm für alle Ein- und Ausgänge, Daisy Seed gesteckt. Stückliste: [hardware/io_board/BOM.md](hardware/io_board/BOM.md). Bestelldatei: `hardware/io_board/plateio_gerber.zip` (z. B. JLCPCB, 2 Lagen, 1,6 mm).

| Block | Schaltung | Seed-Pin |
|---|---|---|
| CV 1–7 | 2 × MCP6004 an 3V3_A, Offset 33k / 2 × 10k | A0–A6 (22–28) |
| ENV OUT / LFO OUT | PWM (TIM5, 58,6 kHz) → 2 × RC 10k/10n → TL074 (U4 B/C) ×2,985 − 4,95 V (Rf 33k, Rg 68k, 22k von 3V3_A) → −4,95…+4,9 V, 1k | A10 (32) / A9 (31) |
| TRIG / CLOCK | 2N3904, 2 × 100k, 1N4148, 10k Pull-up | D1 (2) / D0 (1) |
| X OUT / Y OUT | TL074 nicht invertierend ×1,45 → 0–4,8 V, 1k | DAC 30 / 29 |
| OUT L / R | 1 µF → TL074 invertierend ×3,3, 1k | 18 / 19 |
| EXC IN | TL074 invertierend ×0,1 → 1k → 1 µF (±12 V → ±1,2 V, Seed max. ±1,8 V) | 16 |
| Erweiterung J_EXP | 1×9: A11, D6, UART TX/RX (MIDI), D26, D27, Audio in R, 3V3, GND | 35, 7, 14, 15, 33, 34, 17 |
| Messpunkte J_TEST | 1×5: +12, −12, 3V3_A, Offset, GND | |
| Panel | 1×12: Taster 1–4, LED 1–4 (330 Ω auf der Platine), SCL/SDA (4,7k), 3V3, GND | 3–6, 8–11, 12/13 |
| Strom | Eurorack 10-polig, ±12 V über 1N5817, je 47 µF; VIN = +12 V | 39 |

- Buchsen sind verdrahtet: 2-polige Stiftleisten oben, Pin 1 (eckiges Pad) = Signal, Pin 2 = GND. Bei CV-Buchsen den Schaltkontakt mit Sleeve verbinden.
- Neu bauen: `hardware/io_board/build.sh` (Platzierung aus `design.py`, Freerouting, GND-Flächen, DRC, Gerber).
- Nur DRC und Gerber neu erzeugen, Platzierung und Routing bleiben: `hardware/io_board/build.sh export`.
- Reihenabstand des Seed (15,24 mm), Pin 1 an der USB-Seite und die Audiopegel sind gegen das Datenblatt geprüft.
- AGND und DGND sind auf der Platine eine Masse (eine GND-Fläche auf beiden Lagen).
- CV-Bereich ist ±5 V. 0–10-V-Quellen werden oberhalb von +5 V abgeschnitten.
- Mechanik: Die obere Buchsenreihe und die Taster liegen nah am Schienenbereich (Panel ab ca. 118,5 mm). Der Seed baut gesteckt ca. 15 mm hoch.

## Flashen und Monitor

```sh
cd "../NeuralPlateDaisy"
# einmalig Bootloader: BOOT halten, RESET tippen, BOOT loslassen
make KNOBS=0 program-boot
# App: RESET tippen, solange die LED pulsiert (ca. 2 s)
make KNOBS=0 program-dfu
# serieller Monitor (Ende mit Ctrl-C)
make monitor
```

Parameter und Pins: [config.h](../NeuralPlateDaisy/src/config.h). Firmware: [main.cpp](../NeuralPlateDaisy/src/main.cpp).

## Bela Trill Square

| Trill (Qwiic) | Seed |
|---|---|
| Schwarz, GND | DGND (40) |
| Rot, VCC | 3V3_D (38), **nicht VIN** |
| Blau, SDA | D12 (13) |
| Gelb, SCL | D11 (12) |

Je 2,2–4,7 kΩ von SDA und SCL nach 3V3. I²C-Adresse `0x28`, 400 kHz. Code nicht kompiliert oder getestet:

```cpp
// einmalig nach Init auf I2C_1
uint8_t identify[] = {0x00, 0xFF};
i2c.TransmitBlocking(0x28, identify, 2, 10);
System::Delay(25);
uint8_t offset = 4;
i2c.TransmitBlocking(0x28, &offset, 1, 10);

// alle 10 ms in der Hauptschleife, nie im Audio-Callback
uint8_t d[32];
if(i2c.ReceiveBlocking(0x28, d, 32, 5) == I2CHandle::Result::OK)
{
    auto word = [&](int i) { return (d[i] << 8) | d[i + 1]; };
    int  y = word(0), ySize = word(8), x = word(16), xSize = word(24);
    bool touched = x != 0xFFFF && y != 0xFFFF; // x, y: 0..1792
}
```

Neue Strike-Positionen brauchen einen NN-Durchlauf (geschätzt 10–20 ms). Idee: beim Start ein Raster vorberechnen und bei Berührung nachschlagen.

Quellen: [Datenblatt](https://bela.io/datasheets/trill_datasheet.pdf), [Hardware-Dateien](https://github.com/BelaPlatform/Trill/tree/master/hardware/square/REV_C4), [Arduino-Bibliothek](https://github.com/BelaPlatform/Trill-Arduino)

### Fusion-Modell

Skript: `/Users/momo/Desktop/arduino projekt/TrillSquare/`. In Fusion Shift+S, über **+** den Ordner `TrillSquare` hinzufügen, ausführen. Platine 69,088 × 69,088 × 0,8 mm, Eckradius 2,54. Chip- und R/C-Höhen sind Annahmen.

## PLATEBERT-Panel-Firmware (`make PANEL=1`)

Pins in [panel_config.h](../NeuralPlateDaisy/src/panel_config.h):

| Panel | Seed | Pin |
|---|---|---|
| SIZE, ASP, ALPHA G, ALPHA R, D, Rho, EXC L. (CV über Op-Amp-Stufe) | A0–A6 | 22–28 |
| TRIG (Transistor), schlägt an | D1 | 2 |
| CLOCK (Transistor), 1 Puls = 1 Sequencer-Schritt | D0 | 1 |
| ENV OUT (PWM TIM5 CH1, Standard: Envelope 1, 0…+5 V) | A10 | 32 |
| LFO OUT (PWM TIM5 CH2, Standard: LFO 1, ±5 V) | A9 | 31 |
| Taster 1–4 (links → rechts, gegen GND) | D2–D5 | 3–6 |
| LED 1–4 (Pin → 330 Ω → LED → GND) | D7–D10 | 8–11 |
| Trill SCL / SDA | D11 / D12 | 12 / 13 |
| X OUT / Y OUT (DAC, 0–3,3 V, für 0–5 V ×1,5 verstärken) | DAC 1 / DAC 2 | 30 / 29 |
| EXC IN (Eurorack-Audio vorher abschwächen) | Audio In L | 16 |
| OUT L / R (für Modularpegel verstärken) | Audio Out | 18 / 19 |

Oben links sitzen CLOCK und darunter TRIG (früher GATE), rechts daneben ENV OUT und LFO OUT (früher CV 8). Die Quelle der beiden Ausgänge steht in `kEnvOutSource` / `kLfoOutSource`, sie werden alle 2 ms (Control-Takt) neu gesetzt. A7/A8 sind durch den DAC belegt. CLOCK: Solange Pulse kommen, macht der Sequencer pro Puls einen Schritt; 2 s ohne Puls läuft er wieder im eigenen Tempo. Im Log steht dann `ext-clock`.

### Taster (Standard, wie im Studio)

| Taster | Antippen | Halten + Touch (X / Y) |
|---|---|---|
| 1 (ganz links) | Sequencer **Start** | Morph / Size |
| 4 (ganz rechts) | Sequencer **Stopp** | Pickup L |
| 1+4 | **Step-Modus** an/aus: dann schaltet jeder Taster seinen Schritt | Tempo |
| 2 | (Studio: Ansicht) | Dämpfungs-Tilt / Dämpfung |
| 3 | Stille | η / τ |
| 1+2 | Anschlagen | Anschlaglänge / Anschlagstärke |
| 1+3 | Envelopes auslösen | Env 1 Decay / Menge |
| 2+3 | (Studio: Zeitlupe) | λ / D |
| 2+4 | – | LFO 1 Rate / Tiefe |
| 3+4 | – | Pickup R |
| 1+2+3+4 | Zurücksetzen | – |

LEDs zeigen standardmäßig die Sequencer-Schritte: an = Schritt aktiv, hell = spielt gerade. Im Step-Modus blinkt der laufende Schritt.

Jeder Anschlag (Touch, GATE, Sequencer, Taster) startet beide Envelopes. LFO-, Envelope-Ziele und Formen stellst du im Studio ein.

Belegung ändern: im Studio „Taster & LEDs“ bzw. „Sequencer & Modulation“, **Speichern**, dann `make PANEL=1 program-dfu`. Der Build übernimmt `plate_studio_mapping.json` automatisch.

### Mod-Matrix

CV-Buchsen, LFO 1/2 und Envelope 1/2 sind Quellen, die 13 Klangparameter sind Ziele. Jede Zelle hat eine Menge von −1 bis +1:

- **CV (±5 V) und LFO:** Menge ±1 verschiebt das Ziel um ± die halbe Reglerbreite.
- **Envelope:** Menge ±1 verschiebt um bis zu die ganze Breite.
- **Grundeinstellung:** Jede Buchse wirkt auf den Parameter ihrer Beschriftung.
- **Tiefe/Menge:** LFO-Tiefe und Envelope-Menge skalieren die Quelle für alle ihre Ziele und lassen sich auf Taster legen.

Bearbeiten im Studio-Reiter „Mod-Matrix“. Die Matrix kommt mit **Speichern** auch in die Panel-Firmware.

### z-Ebenen-Limiter

Statt den Ausgang bei ±1 abzuschneiden, begrenzt die Filterbank die Modenenergie:

- **Vorausrechnen:** Die Filterbank rechnet einen Block (1 ms) voraus.
- **Eingriff:** Würde der Block −1 dBFS um den Faktor 1/c überschreiten, blendet der vorherige, noch nicht gespielte Block glatt auf c. Der neue Block und alle Modenzustände werden mit c skaliert. Die Energie verlässt damit die Platte selbst: kein Clipping, kein Pumpen, kein Release.
- **Unter der Decke:** Blöcke bleiben unverändert, ein einzelner Anschlag klingt also exakt gleich.
- **Kosten:** 1 ms Latenz.
- **Anzeige:** Der Monitor zeigt die Pegelreduktion als `limiter -x.x dB`.
- **Ausschalten:** `kLimitCeiling = 0`.

Das Studio verstärkt wie die Firmware: Regler „Ausgang“ unter dem Panel, Standard +18 dB.

## Offen

- Trigger-/Limiter-Firmware flashen; Button, Ton und Trigger testen
- Panel aufbauen und `PANEL=1` auf Hardware testen (Trill-Ausrichtung: `kTrillFlipX/Y`)
- Touch-Anschlag wartet auf die neuen Gains an der Berührstelle (geschätzt 5–10 ms); falls zu träge: vorberechnetes Raster
- Grundwerte gehen beim Ausschalten verloren (noch kein Speichern im Flash)
