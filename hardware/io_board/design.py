"""PLATEBERT I/O board: every jack-side circuit of the Daisy Seed panel on one 2-layer PCB.

Single source of truth for parts, nets and placement. build_pcb.py turns this into a KiCad
board; the BOM and the wiring table are generated from it too.

Board coordinates: millimetres, origin = top-left corner of the board, y down (KiCad).
The jacks sit on the panel and are wired to the 2-pin headers along the top edge
(pin 1 = signal, pin 2 = GND); bridge the switch lug of every CV jack to its sleeve.

Circuits (see DAISY_HARDWARE.md):
  CV 1-7      +-5 V -> inverting MCP6004 stage (3V3_A supply) -> 3.3..0 V at the ADC
  ENV/LFO OUT PWM (TIM5, pins 32 / 31) -> 2-pole RC 10k/10n -> TL074 (U4 B/C) x2.99 with
              -4.95 V offset from 3V3_A -> -4.95..+4.9 V
  TRIG, CLOCK NPN (2N3904) gate inputs -> D1 / D0 (internal + 10k pull-up)
  X/Y OUT     DAC 0..3.3 V -> TL074 non-inverting x1.45 -> 0..4.8 V (X on U3, Y on U4)
  OUT L/R     Seed line out -> 1 uF -> TL074 inverting x3.3 -> about 10 Vpp
  EXC IN      Eurorack audio -> TL074 inverting x0.1 -> 1 uF -> Seed audio in L
              (Seed audio in: AC coupled, 30k, abs. max +-1.8 V -> +-12 V in gives +-1.2 V)
  Panel       buttons, LEDs (330R on board), Trill I2C (4.7k pull-ups) on one 1x12 header
  Power       Eurorack 10-pin, +12 V and -12 V through 1N5817, 47 uF each; VIN = +12 V
"""

W, H = 76.0, 106.0
GND = "GND"

# ---- footprints (KiCad standard library) ---------------------------------------------------
FP_R = ("Resistor_THT", "R_Axial_DIN0207_L6.3mm_D2.5mm_P2.54mm_Vertical")
FP_C = ("Capacitor_THT", "C_Disc_D5.0mm_W2.5mm_P2.50mm")
FP_CP = ("Capacitor_THT", "CP_Radial_D6.3mm_P2.50mm")
FP_D_SIG = ("Diode_THT", "D_DO-35_SOD27_P7.62mm_Horizontal")
FP_D_PWR = ("Diode_THT", "D_DO-41_SOD81_P10.16mm_Horizontal")
FP_Q = ("Package_TO_SOT_THT", "TO-92_Inline")
FP_DIP8 = ("Package_DIP", "DIP-8_W7.62mm_Socket")
FP_DIP14 = ("Package_DIP", "DIP-14_W7.62mm_Socket")
FP_HDR2 = ("Connector_PinHeader_2.54mm", "PinHeader_1x02_P2.54mm_Vertical")
FP_HDR12 = ("Connector_PinHeader_2.54mm", "PinHeader_1x12_P2.54mm_Vertical")
FP_HDR9 = ("Connector_PinHeader_2.54mm", "PinHeader_1x09_P2.54mm_Vertical")
FP_HDR5 = ("Connector_PinHeader_2.54mm", "PinHeader_1x05_P2.54mm_Vertical")
FP_PWR = ("Connector_IDC", "IDC-Header_2x05_P2.54mm_Vertical")
FP_HOLE = ("MountingHole", "MountingHole_3.2mm_M3")
FP_SEED = ("local", "DaisySeed_Socket")  # generated in build_pcb.py

parts = []   # dicts: ref, value, fp, x, y, rot, pads {pad: net}, (optional) label
labels = []  # silkscreen texts: (text, x, y, size[, angle])
_count = {}


def _ref(prefix):
    _count[prefix] = _count.get(prefix, 0) + 1
    return "%s%d" % (prefix, _count[prefix])


def part(prefix, value, fp, x, y, rot, pads, ref=None):
    p = dict(ref=ref or _ref(prefix), value=value, fp=fp, x=x, y=y, rot=rot, pads=pads)
    parts.append(p)
    return p


# Vertical two-pin parts: pad 1 at (x, y), pad 2 at (x, y + pitch).
def R(value, a, b, x, y):
    return part("R", value, FP_R, x, y, 270, {"1": a, "2": b})


def C(value, a, b, x, y):
    return part("C", value, FP_C, x, y, 270, {"1": a, "2": b})


def CP(value, plus, minus, x, y):
    return part("C", value, FP_CP, x, y, 270, {"1": plus, "2": minus})


# ---- Daisy Seed (40-pin socket, USB end at the left board edge) -------------------------------
SEED_X, SEED_Y = 5.0, 80.0          # pin 40 (top row) / pin 1 (bottom row) x, top row y
SEED_ROW = 15.24
seed = {n: "" for n in range(1, 41)}


def seed_pin(pin, net):
    seed[pin] = net


def seed_xy(pin):
    """Board position of a Seed pin: pins 1-20 bottom row left->right, 21-40 top row right->left."""
    if pin <= 20:
        return SEED_X + (pin - 1) * 2.54, SEED_Y + SEED_ROW
    return SEED_X + (40 - pin) * 2.54, SEED_Y


seed_pin(20, GND)
seed_pin(40, GND)
seed_pin(21, "3V3_A")
seed_pin(38, "3V3_D")
seed_pin(39, "+12V")

# ---- jack headers along the top edge -------------------------------------------------------------
JACKS_A = [("CV1", "SIZE"), ("CV2", "ASP"), ("CV3", "ALPHA G"), ("CV4", "ALPHA R"),
           ("CV5", "D"), ("CV6", "Rho"), ("CV7", "EXC L."), ("LFO", "LFO OUT")]
JACKS_B = [("TRIG", "TRIG"), ("CLK", "CLOCK"), ("ENV", "ENV OUT"), ("XOUT", "X OUT"), ("YOUT", "Y OUT"),
           ("OUTL", "OUT L"), ("OUTR", "OUT R"), ("EXCIN", "EXC IN")]
JACK_X0, JACK_PITCH = 8.5, 7.9
ROW_A_Y, ROW_B_Y = 4.0, 10.6
jack_net = {}
for row, y in ((JACKS_A, ROW_A_Y), (JACKS_B, ROW_B_Y)):
    for i, j in enumerate(row):
        if not j:
            continue
        name, text = j
        x = JACK_X0 + i * JACK_PITCH
        net = name + "_JACK"
        jack_net[name] = net
        # horizontal: pad 1 left (signal), pad 2 right (GND)
        part("J", text, FP_HDR2, x, y, 270, {"1": net, "2": GND}, ref="J_" + name)
        labels.append((text, x + 1.27, y - 2.0 if y == ROW_A_Y else y + 2.2, 0.9))

# ---- CV inputs: 2 x MCP6004 ------------------------------------------------------------------
CV_ADC_PIN = [22, 23, 24, 25, 26, 27, 28]   # A0..A6
OFFS = "OFFSET"


def dip14(ref, value, cx, y, pins, supply_pos, supply_neg):
    """DIP-14, pin 1 top-left; left column x = cx - 3.81, right column x = cx + 3.81."""
    pads = {str(k): v for k, v in pins.items()}
    pads["4"] = supply_pos
    pads["11"] = supply_neg
    return part("U", value, FP_DIP14, cx - 3.81, y, 0, pads, ref=ref)


def opamp_pins(ch, minus, plus, out):
    """MCP6004/TL074 channel pin numbers (out, -, +)."""
    return {0: {1: out, 2: minus, 3: plus}, 1: {7: out, 6: minus, 5: plus},
            2: {8: out, 9: minus, 10: plus}, 3: {14: out, 13: minus, 12: plus}}[ch]


def cv_cluster(k, x0, y0):
    """Parts of CV channel k (1-based) in a 3 x 2 grid, column pitch 4 mm, row pitch 6.4 mm."""
    jack, n, o, adc = jack_net["CV%d" % k], "CV%d_N" % k, "CV%d_O" % k, "ADC%d" % k
    R("100k", jack, n, x0, y0)            # Rin
    R("33k", n, o, x0 + 4, y0)            # Rf
    C("1n", n, o, x0 + 8, y0)             # Cf (102)
    R("1k", o, adc, x0, y0 + 6.4)         # Ro
    C("10n", adc, GND, x0 + 4, y0 + 6.4)  # Ca (103)
    seed_pin(CV_ADC_PIN[k - 1], adc)
    return n, o


CV_TOP, CV_LOW = 17.0, 31.0
for half, (ucx, ref) in enumerate(((19.0, "U1"), (57.0, "U2"))):
    pins = {}
    # channel -> cluster position: A top-left, B bottom-left, C bottom-right, D top-right
    spots = [(ucx - 16, CV_TOP), (ucx - 16, CV_LOW), (ucx + 8, CV_LOW), (ucx + 8, CV_TOP)]
    for ch in range(4):
        k = half * 4 + ch + 1
        if k > len(CV_ADC_PIN):   # U2 channel D unused: follower on the offset
            pins.update(opamp_pins(ch, "U2_SPARE", OFFS, "U2_SPARE"))
            continue
        n, o = cv_cluster(k, *spots[ch])
        pins.update(opamp_pins(ch, n, OFFS, o))
    dip14(ref, "MCP6004", ucx, 22.0, pins, "3V3_A", GND)
    C("100n", "3V3_A", GND, ucx - 1.25, 41.0)   # decoupling (104)

# shared offset divider: 33k / (10k + 10k) -> 1.245 V
R("33k", "3V3_A", OFFS, 31.0, 43.0)
R("10k", OFFS, "OFFS_MID", 35.0, 43.0)
R("10k", "OFFS_MID", GND, 39.0, 43.0)
C("100n", OFFS, GND, 43.0, 43.0)

# ---- gate inputs: TRIG -> D1 (pin 2), CLOCK -> D0 (pin 1) -------------------------------------
for name, pin, y0 in (("TRIG", 2, 51.0), ("CLK", 1, 63.0)):
    jack, base, col = jack_net[name], name + "_B", name + "_GATE"
    R("100k", jack, base, 2.5, y0)                 # base resistor
    R("100k", base, GND, 6.5, y0)                  # base to GND
    part("D", "1N4148", FP_D_SIG, 10.5, y0, 270, {"1": base, "2": GND})   # ring (K) to base
    part("Q", "2N3904", FP_Q, 13.6, y0 + 3.0, 0, {"1": GND, "2": base, "3": col})  # E B C
    labels.append(("E B C", 14.87, y0 + 5.6, 0.7))
    R("10k", "3V3_D", col, 19.2, y0)               # pull-up (optional, internal one is on)
    seed_pin(pin, col)

# ---- audio: TL074 (OUT L, OUT R, EXC IN, spare) -----------------------------------------------
AU_CX, AU_Y = 38.0, 51.0
au = {}
for ch, (name, pin, y0) in enumerate((("OUTL", 18, 51.0), ("OUTR", 19, 63.0))):
    src, cin, n, o = "SEED_" + name, name + "_C", name + "_N", name + "_O"
    seed_pin(pin, src)
    C("1u", src, cin, 23.0, y0)                    # coupling (105)
    R("10k", cin, n, 27.0, y0)                     # Rin
    R("33k", n, o, 23.0, y0 + 6.0)                 # Rf -> gain -3.3
    R("1k", o, jack_net[name], 27.0, y0 + 6.0)     # output protection
    au.update(opamp_pins(ch, n, GND, o))
# EXC IN on channel C (pins 8-10), attenuate x0.1 into Seed audio in L (pin 16)
R("100k", jack_net["EXCIN"], "EXC_N", 45.5, 62.0)
R("10k", "EXC_N", "EXC_O", 49.5, 62.0)
R("1k", "EXC_O", "EXC_C", 45.5, 68.0)
C("1u", "EXC_C", "SEED_EXCIN", 49.5, 68.0)
seed_pin(16, "SEED_EXCIN")
au.update(opamp_pins(2, "EXC_N", GND, "EXC_O"))


# ---- X / Y OUT: DAC1 (pin 30) = X on U3 channel D, DAC2 (pin 29) = Y on U4 channel A ---------
def xy_out(name, pin, spots):
    """Non-inverting, gain 1 + 10k/22k = 1.45: 0..3.3 V -> 0..4.8 V."""
    dac, n, o = "DAC_" + name[0], name + "_N", name + "_O"
    seed_pin(pin, dac)
    R("10k", o, n, *spots[0])                      # Rf
    R("22k", n, GND, *spots[1])                    # Rg
    R("1k", o, jack_net[name], *spots[2])          # output protection
    return dac, n, o


dac, n, o = xy_out("XOUT", 30, ((45.5, 56.5), (49.5, 56.5), (53.5, 56.5)))
au.update(opamp_pins(3, n, dac, o))
dip14("U3", "TL074", AU_CX, AU_Y, au, "+12V", "-12V")
C("100n", "+12V", GND, 45.5, 51.0)
C("100n", "-12V", GND, 49.5, 51.0)

XY_CX, XY_Y = 66.0, 51.0
dac, n, o = xy_out("YOUT", 29, ((57.5, 51.0), (57.5, 57.0), (57.5, 63.0)))
yy = dict(opamp_pins(0, n, dac, o))


# ---- ENV OUT / LFO OUT: PWM -> 2-pole RC -> TL074 non-inverting with offset ---------------------
# Vout = Vf * (1 + 33k/68k + 33k/22k) - 3.3 V * 33k/22k = 2.985 * Vf - 4.95 V
# PWM about 58.6 kHz (12 bit), RC corner 1.6 kHz twice -> a few mV ripple, ~0.2 ms settling
def mod_out(name, pin, ch, filt, amp, flip=(False, False, False)):
    """amp: positions of Rf, Ro, Rg, Rout; flip swaps the pad order (pad 1 = first net)."""
    pwm, a, f, n, o = "PWM_" + name, name + "_RC", name + "_F", name + "_N", name + "_O"
    seed_pin(pin, pwm)
    R("10k", pwm, a, *filt[0])
    C("10n", a, GND, *filt[1])
    R("10k", a, f, *filt[2])
    C("10n", f, GND, *filt[3])
    for (va, na, nb), fl, pos in zip((("33k", o, n), ("22k", n, "3V3_A"), ("68k", n, GND)), flip, amp):
        R(va, *((nb, na) if fl else (na, nb)), *pos)   # Rf, Ro (offset from 3V3_A LDO), Rg
    R("1k", o, jack_net[name], *amp[3])            # output protection
    return opamp_pins(ch, n, f, o)


ROW = 73.0   # filters in the row above the Seed, next to the PWM pins
yy.update(mod_out("ENV", 32, 1, ((19.7, ROW), (16.65, ROW), (13.6, ROW), (6.9, ROW)),
                  ((57.3, 68.5), (54.2, 68.5), (54.3, 62.6), (24.5, 43.0))))
# output resistors near the jack headers (low-impedance line, protection at the jack end)
yy.update(mod_out("LFO", 31, 2, ((30.5, ROW), (33.55, ROW), (36.6, ROW), (39.65, ROW)),
                  ((73.5, 63.7), (73.5, 52.9), (73.5, 58.3), (65.0, 17.0)),
                  # pads: Rf n|o beside pins 9|8, Rg GND|n and Ro 3V3_A|n stacked above
                  flip=(True, True, True)))
# channel D unused: + to GND, output tied to -
yy.update({12: GND, 13: "SPARE_D", 14: "SPARE_D"})
dip14("U4", "TL074", XY_CX, XY_Y, yy, "+12V", "-12V")
C("100n", "+12V", GND, 62.0, 69.5)
C("100n", "-12V", GND, 66.0, 69.5)

# ---- panel header: buttons, LEDs, Trill ---------------------------------------------------------
PANEL = [("BTN1", 3), ("BTN2", 4), ("BTN3", 5), ("BTN4", 6),
         ("LED1", 8), ("LED2", 9), ("LED3", 10), ("LED4", 11),
         ("SCL", 12), ("SDA", 13), ("3V3_D", None), (GND, None)]
hdr = {}
for i, (net, pin) in enumerate(PANEL):
    hdr[str(i + 1)] = net
    if pin is None:
        continue
    if net.startswith("LED"):
        seed_pin(pin, "SEED_" + net)
    else:
        seed_pin(pin, net)
part("J", "PANEL", FP_HDR12, 8.6, 102.5, 270, hdr, ref="J_PANEL")
# one vertical label per pin: a single text line drifted against the 2.54 mm pitch ("GND" sat
# above the 3V3 pin); y = 98.4 keeps clear of the Seed outline and the LED1 via at x 31, y 100
PANEL_TEXT = ['BTN1', 'BTN2', 'BTN3', 'BTN4', 'LED1', 'LED2', 'LED3', 'LED4', 'SCL', 'SDA', '3V3', 'GND']
for i, text in enumerate(PANEL_TEXT):
    labels.append((text, 8.6 + i * 2.54, 98.4, 0.8, 90))
for i in range(4):
    R("330", "SEED_LED%d" % (i + 1), "LED%d" % (i + 1), 40.0 + i * 3.05, 100.0)
R("4.7k", "3V3_D", "SCL", 52.2, 100.0)
R("4.7k", "3V3_D", "SDA", 55.25, 100.0)

# ---- expansion: every Seed pin the board does not use, for later ideas --------------------------
# A11 = one more ADC input (A9/A10 drive LFO/ENV OUT), D13/D14 = USART1 TX/RX (e.g. MIDI),
# audio in R (+-1.8 V max)
EXP = [("A11", 35), ("D6", 7), ("TX", 14), ("RX", 15), ("D26", 33), ("D27", 34),
       ("INR", 17), ("3V3", None), (GND, None)]
exp = {}
for i, (name, pin) in enumerate(EXP):
    net = {"3V3": "3V3_D", GND: GND}.get(name, "EXP_" + name)
    exp[str(i + 1)] = net
    if pin:
        seed_pin(pin, net)
part("J", "EXP", FP_HDR9, 50.54, 47.5, 270, exp, ref="J_EXP")
labels.append(("A11 D6 TX RX D26 D27 INR 3V3 GND", 60.7, 45.4, 0.7))

# ---- test points: supplies and the CV offset ----------------------------------------------------
part("J", "TEST", FP_HDR5, 2.3, 44.2, 270,
     {"1": "+12V", "2": "-12V", "3": "3V3_A", "4": OFFS, "5": GND}, ref="J_TEST")
labels.append(("+12 -12 3V3A OFS GND", 7.38, 46.5, 0.7))

# ---- power ------------------------------------------------------------------------------------
# Eurorack 10-pin: 1/2 = -12 V (red stripe), 3-8 = GND, 9/10 = +12 V
part("J", "EURORACK", FP_PWR, 69.0, 82.0, 0,
     {"1": "-12V_IN", "2": "-12V_IN", "3": GND, "4": GND, "5": GND, "6": GND, "7": GND,
      "8": GND, "9": "+12V_IN", "10": "+12V_IN"}, ref="J_PWR")
labels.append(("-12V", 66.0, 79.0, 0.8))
part("D", "1N5817", FP_D_PWR, 59.5, 76.5, 270, {"1": "+12V", "2": "+12V_IN"})    # K to circuit
part("D", "1N5817", FP_D_PWR, 63.0, 76.5, 270, {"1": "-12V_IN", "2": "-12V"})    # K to connector
CP("47u", "+12V", GND, 61.0, 91.5)
CP("47u", GND, "-12V", 61.0, 99.0)

# ---- Daisy Seed and mounting holes ------------------------------------------------------------------
part("U", "DaisySeed", FP_SEED, SEED_X, SEED_Y, 0, {str(k): v for k, v in seed.items() if v},
     ref="U5")
for i, (x, y) in enumerate(((3.2, 3.2), (W - 3.2, 3.2), (3.2, H - 3.2), (W - 3.2, H - 3.2))):
    part("H", "M3", FP_HOLE, x, y, 0, {}, ref="H%d" % (i + 1))

labels.append(("PLATEBERT I/O", 68.8, 25.0, 1.1))   # in the gap left by the old CV 8 stage
labels.append(("USB", 1.6, SEED_Y + SEED_ROW / 2, 1.0))
