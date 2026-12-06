# PLATEBERT I/O-Platine: Stückliste

Alles THT (bedrahtet). Referenzen wie auf der Platine.

## Auf der Platine

| Anz. | Wert | Bauteil / Bauform | Code | Referenzen | Wofür |
|---:|---|---|---|---|---|
| 12 | 100 kΩ | Widerstand 1/4 W, 1 % | | R1 R4 R7 R10 R13 R16 R19 R25 R26 R28 R29 R37 | CV-Rin (7), Gate-Basis (4), EXC-IN-Rin (1) |
| 12 | 33 kΩ | Widerstand 1/4 W, 1 % | | R2 R5 R8 R11 R14 R17 R20 R22 R32 R35 R48 R54 | CV-Rf (7), Offset R1 (1), Audio-Rf (2), ENV/LFO-Rf (2) |
| 13 | 10 kΩ | Widerstand 1/4 W, 1 % | | R23 R24 R27 R30 R31 R34 R38 R40 R43 R46 R47 R52 R53 | Offset R2 (2), Gate-Pull-up (2), Audio-Rin (2), EXC-IN-Rf (1), X/Y-Rf (2), ENV/LFO-Filter (4) |
| 4 | 22 kΩ | Widerstand 1/4 W, 1 % | | R41 R44 R49 R55 | X/Y-Rg (2), ENV/LFO-Offset von 3V3_A (2) |
| 2 | 68 kΩ | Widerstand 1/4 W, 1 % | | R50 R56 | ENV/LFO-Rg |
| 14 | 1 kΩ | Widerstand 1/4 W | | R3 R6 R9 R12 R15 R18 R21 R33 R36 R39 R42 R45 R51 R57 | CV-Ausgang (7), Ausgangsschutz (7) |
| 4 | 330 Ω | Widerstand 1/4 W | | R58–R61 | LED-Vorwiderstände |
| 2 | 4,7 kΩ | Widerstand 1/4 W | | R62 R63 | I²C-Pull-ups Trill |
| 7 | 1 nF | Keramik, RM 2,5 mm | 102 | C1 C3 C5 C7 C10 C12 C14 | CV-Cf |
| 11 | 10 nF | Keramik, RM 2,5 mm | 103 | C2 C4 C6 C8 C11 C13 C15 C23–C26 | CV am ADC (7), ENV/LFO-Filter (4) |
| 7 | 100 nF | Keramik, RM 2,5 mm | 104 | C9 C16 C17 C21 C22 C27 C28 | Abblock (6), Offset (1) |
| 3 | 1 µF | Keramik (X7R) oder Folie, RM 2,5 mm | 105 | C18 C19 C20 | Audio-Koppelkondensatoren |
| 2 | 47 µF / 25 V | Elko radial, Ø 6,3 mm, RM 2,5 mm | | C29 C30 | Versorgung +12 V und −12 V |
| 2 | MCP6004 | Quad-Op-Amp, DIP-14 | | U1 U2 | CV 1–7 (an 3,3 V), 1 Kanal frei |
| 2 | TL074 | Quad-Op-Amp, DIP-14 | | U3 U4 | U3: OUT L, OUT R, EXC IN, X OUT. U4: Y OUT, ENV OUT, LFO OUT, 1 Kanal frei. An ±12 V |
| 4 | | IC-Sockel DIP-14 | | U1–U4 | |
| 2 | 2N3904 | NPN, TO-92 (BC547 geht, andere Pinbelegung!) | | Q1 Q2 | TRIG, CLOCK |
| 2 | 1N4148 | Diode, DO-35 | | D1 D2 | Gate-Schutz |
| 2 | 1N5817 | Schottky, DO-41 | | D3 D4 | Verpolschutz ±12 V |
| 2 | | Buchsenleiste 1×20, RM 2,54 mm | | U5 | Steckplatz Daisy Seed |
| 1 | | Wannenstecker 2×5, RM 2,54 mm | | J_PWR | Eurorack-Strom |
| 16 | | Stiftleiste 1×2, RM 2,54 mm (oder Kabel direkt einlöten) | | J_CV1–7, J_LFO, J_TRIG, J_CLK, J_ENV, J_XOUT, J_YOUT, J_OUTL, J_OUTR, J_EXCIN | Kabel zu den Buchsen |
| 1 | | Stiftleiste 1×12, RM 2,54 mm | | J_PANEL | Taster, LEDs, Trill |
| 1 | | Stiftleiste 1×9, RM 2,54 mm (optional) | | J_EXP | Erweiterung: freie Seed-Pins |
| 1 | | Stiftleiste 1×5, RM 2,54 mm (optional) | | J_TEST | Messpunkte für Inbetriebnahme |

## Dazu (nicht auf der Platine)

| Anz. | Teil | Hinweis |
|---:|---|---|
| 1 | Daisy Seed | |
| 16 | Klinkenbuchse 3,5 mm mono (Thonkiconn PJ398SM o. ä.) | CV-Buchsen: Schaltkontakt mit Sleeve brücken |
| 4 | Taster zum Einbau ins Panel (Schließer, mit Mutter, z. B. Ø 7 mm) | ein Bein an BTN1–4, das andere an GND; Gehäusetiefe beachten (Schiene ab y ≈ 118,5 mm) |
| 4 | LED 3 mm + Fassung (Kunststoff/Metall) | Anode (langes Bein) an LED1–4, Kathode an GND; 330 Ω sind auf der Platine |
| 1 | Bela Trill Square + Qwiic-Kabel | |
| 1 | Eurorack-Flachbandkabel 10→16 polig | |
| 4 | Abstandsbolzen M2 + Schrauben M2 | Platinenbefestigung (Bohrung 2,2 mm, 3,2 mm von den Kanten) |
| 16 + | Litze, Buchsenleisten-Stecker 1×2 (optional) | Verbindung Platine ↔ Buchsen |

Kurz: Widerstände 100k ×12, 33k ×12, 10k ×13, 22k ×4, 68k ×2, 1k ×14, 330 ×4, 4,7k ×2 · Kondensatoren 102 ×7, 103 ×11, 104 ×7, 105 ×3, 47 µF ×2.

## Verdrahtung J_PANEL (1×12)

Auf der Platine steht die Belegung senkrecht über jedem Pin (BTN1 … GND).

| Pin | Signal | Seed | Anschluss |
|---:|---|---|---|
| 1–4 | BTN1–BTN4 | D2–D5 | Taster 1–4 (links → rechts), anderes Bein an GND |
| 5–8 | LED1–LED4 | D7–D10 über 330 Ω | LED-Anode (langes Bein) |
| 9 | SCL | D11 | Trill SCL (Qwiic gelb) |
| 10 | SDA | D12 | Trill SDA (Qwiic blau) |
| 11 | 3V3 | 3V3_D | Trill VCC (Qwiic rot) |
| 12 | GND | | gemeinsame Masse: Taster, LED-Kathoden, Trill (Qwiic schwarz) |

## J_EXP (1×9, optional): freie Seed-Pins

Nichts davon ist im Moment in der Firmware belegt. Alles 3,3-V-Logik, **keine** Eurorack-Pegel direkt anschließen.

| Pin | Signal | Seed-Pin | Möglich zum Beispiel |
|---:|---|---:|---|
| 1 | A11 | 35 | weiterer ADC (Poti, CV über eigenen Op-Amp-Eingang) |
| 2 | D6 | 7 | Taster, LED, Gate |
| 3 | TX (USART1) | 14 | MIDI OUT |
| 4 | RX (USART1) | 15 | MIDI IN (über Optokoppler) |
| 5 | D26 | 33 | Taster, LED |
| 6 | D27 | 34 | Taster, LED |
| 7 | INR | 17 | Audio-Eingang R: wechselspannungsgekoppelt, max. ±1,8 V, also nur über einen Abschwächer wie bei EXC IN |
| 8 | 3V3 | 38 | 3,3 V digital |
| 9 | GND | | |

## J_TEST (1×5, optional): Messpunkte

Liegt links an der Platinenkante, Pin 1 (eckiges Pad) links. Vor dem ersten Einstecken der Chips und des Seeds messen.

| Pin | Signal | Soll |
|---:|---|---|
| 1 | +12V | ca. +11,7 V (nach Schottky) |
| 2 | −12V | ca. −11,7 V |
| 3 | 3V3_A | 3,3 V (erst mit gestecktem Seed) |
| 4 | OFS | ca. 1,24 V (erst mit gestecktem Seed) |
| 5 | GND | |

## ENV OUT / LFO OUT

PWM vom Seed (TIM5, 58,6 kHz) → 10k/10n → 10k/10n → TL074 (U4 Kanal B / C), nicht invertierend:
Vout = 2,985 · Vfilter − 4,95 V (Rf 33k, Rg 68k, 22k von 3V3_A) → −4,95 … +4,9 V, 1 kΩ zur Buchse.
Die beiden 1-kΩ-Schutzwiderstände sitzen nahe den Stiftleisten (R51 links mittig neben J_TEST, R57 rechts oben im alten CV-8-Platz).
Nach dem Aufbau mit dem Multimeter 0 % und 100 % messen und `kModOutOffsetV` / `kModOutSpanV` in `panel_config.h` anpassen.
