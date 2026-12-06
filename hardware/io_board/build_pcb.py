"""Builds plateio.kicad_pcb from design.py with KiCad's pcbnew API.

Run with KiCad's own Python (see build.sh):
    <KiCad.app>/Contents/Frameworks/Python.framework/Versions/3.9/bin/python3 build_pcb.py place
    ... route (freerouting) ...
    <python> build_pcb.py finish
"""

import os
import sys

import pcbnew

import design as d

HERE = os.path.dirname(os.path.abspath(__file__))
PCB = os.path.join(HERE, "plateio.kicad_pcb")
DSN = os.path.join(HERE, "build", "plateio.dsn")
SES = os.path.join(HERE, "build", "plateio.ses")
FP_DIR = os.environ.get(
    "KICAD_FP", "/Volumes/KiCad/KiCad/KiCad.app/Contents/SharedSupport/footprints")

OX, OY = 100.0, 60.0          # board origin on the KiCad page
POWER_NETS = ["GND", "+12V", "-12V", "+12V_IN", "-12V_IN", "3V3_A", "3V3_D"]
TRACK, TRACK_PWR, CLEAR = 0.3, 0.6, 0.2

# footprints whose rotation in design.py assumes pads along +y must turn the other way
ROT_FIX = {n: 180 for n in ("PinHeader_1x02_P2.54mm_Vertical", "PinHeader_1x05_P2.54mm_Vertical",
                            "PinHeader_1x09_P2.54mm_Vertical", "PinHeader_1x10_P2.54mm_Vertical", "PinHeader_1x12_P2.54mm_Vertical")}


def mm(x, y):
    return pcbnew.VECTOR2I_MM(OX + x, OY + y)


def seed_footprint(board):
    fp = pcbnew.FOOTPRINT(board)
    fp.SetFPID(pcbnew.LIB_ID("local", "DaisySeed_Socket"))
    fp.SetPosition(mm(0, 0))   # before adding children: their positions are absolute
    for pin in range(1, 41):
        x, y = d.seed_xy(pin)
        pad = pcbnew.PAD(fp)
        pad.SetNumber(str(pin))
        pad.SetAttribute(pcbnew.PAD_ATTRIB_PTH)
        pad.SetShape(pcbnew.PAD_SHAPE_RECT if pin == 1 else pcbnew.PAD_SHAPE_CIRCLE)
        pad.SetSize(pcbnew.VECTOR2I_MM(1.7, 1.7))
        pad.SetDrillSize(pcbnew.VECTOR2I_MM(1.0, 1.0))
        pad.SetLayerSet(pad.PTHMask())
        pad.SetPosition(mm(x, y))
        fp.Add(pad)
    # Seed outline 51 x 18 mm, centred on the two rows, USB at the pin 1/40 end
    x0, x1 = d.SEED_X - 1.37, d.SEED_X + 19 * 2.54 + 1.37
    yc = d.SEED_Y + d.SEED_ROW / 2
    for layer, grow in ((pcbnew.F_SilkS, 0.0), (pcbnew.F_CrtYd, 0.5)):
        r = pcbnew.PCB_SHAPE(fp)
        r.SetShape(pcbnew.SHAPE_T_RECT)
        r.SetStart(mm(x0 - grow, yc - 9 - grow))
        r.SetEnd(mm(x1 + grow, yc + 9 + grow))
        r.SetLayer(layer)
        r.SetWidth(pcbnew.FromMM(0.15 if layer == pcbnew.F_SilkS else 0.05))
        fp.Add(r)
    for text, x, y in (("DAISY SEED", (x0 + x1) / 2, yc), ("1", d.SEED_X - 2.6, d.SEED_Y + d.SEED_ROW),
                       ("40", d.SEED_X - 2.9, d.SEED_Y)):
        t = pcbnew.PCB_TEXT(fp)
        t.SetText(text)
        t.SetPosition(mm(x, y))
        t.SetLayer(pcbnew.F_SilkS)
        t.SetTextSize(pcbnew.VECTOR2I_MM(1.2, 1.2) if len(text) > 2 else pcbnew.VECTOR2I_MM(0.9, 0.9))
        t.SetTextThickness(pcbnew.FromMM(0.15))
        fp.Add(t)
    return fp


def add_text(board, text, x, y, size, angle=0):
    t = pcbnew.PCB_TEXT(board)
    t.SetText(text)
    t.SetPosition(mm(x, y))
    t.SetLayer(pcbnew.F_SilkS)
    t.SetTextSize(pcbnew.VECTOR2I_MM(size, size))
    # stroke >= 0.16 mm: JLCPCB prints silkscreen lines below 0.153 mm unreliably
    t.SetTextThickness(pcbnew.FromMM(max(0.16, size * 0.15)))
    if angle:
        t.SetTextAngleDegrees(angle)
    board.Add(t)


def outline(board):
    pts = [(0, 0), (d.W, 0), (d.W, d.H), (0, d.H)]
    for (ax, ay), (bx, by) in zip(pts, pts[1:] + pts[:1]):
        s = pcbnew.PCB_SHAPE(board)
        s.SetShape(pcbnew.SHAPE_T_SEGMENT)
        s.SetStart(mm(ax, ay))
        s.SetEnd(mm(bx, by))
        s.SetLayer(pcbnew.Edge_Cuts)
        s.SetWidth(pcbnew.FromMM(0.1))
        board.Add(s)


def edge_keepout(board, w=0.7):
    """Rule areas along the board edge so the router keeps tracks and vias >= 0.5 mm from it."""
    for x0, y0, x1, y1 in ((0, 0, d.W, w), (0, d.H - w, d.W, d.H), (0, 0, w, d.H), (d.W - w, 0, d.W, d.H)):
        z = pcbnew.ZONE(board)
        z.SetIsRuleArea(True)
        z.SetDoNotAllowTracks(True)
        z.SetDoNotAllowVias(True)
        z.SetDoNotAllowZoneFills(False)
        z.SetDoNotAllowPads(False)
        z.SetDoNotAllowFootprints(False)
        z.SetLayerSet(pcbnew.LSET.AllCuMask())
        poly = z.Outline()
        poly.NewOutline()
        for x, y in ((x0, y0), (x1, y0), (x1, y1), (x0, y1)):
            poly.Append(pcbnew.FromMM(OX + x), pcbnew.FromMM(OY + y))
        board.Add(z)


def netclasses(board):
    ds = board.GetDesignSettings()
    ns = ds.m_NetSettings
    default = ns.GetDefaultNetclass()
    default.SetTrackWidth(pcbnew.FromMM(TRACK))
    default.SetClearance(pcbnew.FromMM(CLEAR))
    default.SetViaDiameter(pcbnew.FromMM(0.8))
    default.SetViaDrill(pcbnew.FromMM(0.4))
    pwr = pcbnew.NETCLASS("Power")
    pwr.SetTrackWidth(pcbnew.FromMM(TRACK_PWR))
    pwr.SetClearance(pcbnew.FromMM(CLEAR))
    pwr.SetViaDiameter(pcbnew.FromMM(1.0))
    pwr.SetViaDrill(pcbnew.FromMM(0.5))
    ns.SetNetclass("Power", pwr)
    for n in POWER_NETS:
        ns.SetNetclassPatternAssignment(n, "Power")
    ds.SetCopperLayerCount(2)


def place():
    board = pcbnew.NewBoard(PCB)
    netclasses(board)
    nets = {}
    for p in d.parts:
        for n in p["pads"].values():
            if n and n not in nets:
                ni = pcbnew.NETINFO_ITEM(board, n)
                board.Add(ni)
                nets[n] = ni
    for p in d.parts:
        lib, name = p["fp"]
        if lib == "local":
            fp = seed_footprint(board)
        else:
            fp = pcbnew.FootprintLoad(os.path.join(FP_DIR, lib + ".pretty"), name)
            if fp is None:
                raise SystemExit("footprint missing: %s:%s" % (lib, name))
            fp.SetPosition(mm(p["x"], p["y"]))
            fp.SetOrientationDegrees((p["rot"] + ROT_FIX.get(name, 0)) % 360)
        fp.SetReference(p["ref"])
        fp.SetValue(p["value"])
        fp.Reference().SetTextSize(pcbnew.VECTOR2I_MM(0.8, 0.8))
        fp.Reference().SetTextThickness(pcbnew.FromMM(0.12))
        fp.Value().SetVisible(False)
        if lib in ("local", "MountingHole") or p["ref"] == "J_TEST":   # J_TEST has its own label
            fp.Reference().SetVisible(False)
        for pad in fp.Pads():
            net = p["pads"].get(pad.GetNumber())
            if net:
                pad.SetNet(nets[net])
        board.Add(fp)
    outline(board)
    edge_keepout(board)
    for lab in d.labels:
        add_text(board, *lab)
    board.Save(PCB)
    os.makedirs(os.path.dirname(DSN), exist_ok=True)
    if not pcbnew.ExportSpecctraDSN(board, DSN):
        raise SystemExit("DSN export failed")
    print("placed %d parts, %d nets -> %s" % (len(d.parts), len(nets), DSN))


def zone(board, layer, net):
    z = pcbnew.ZONE(board)
    z.SetLayer(layer)
    z.SetNet(net)
    m = 0.4
    poly = z.Outline()
    poly.NewOutline()
    for x, y in ((m, m), (d.W - m, m), (d.W - m, d.H - m), (m, d.H - m)):
        poly.Append(pcbnew.FromMM(OX + x), pcbnew.FromMM(OY + y))
    z.SetLocalClearance(pcbnew.FromMM(0.3))
    z.SetMinThickness(pcbnew.FromMM(0.25))
    z.SetPadConnection(pcbnew.ZONE_CONNECTION_THERMAL)
    z.SetThermalReliefGap(pcbnew.FromMM(0.4))
    z.SetThermalReliefSpokeWidth(pcbnew.FromMM(0.5))
    z.SetIslandRemovalMode(pcbnew.ISLAND_REMOVAL_MODE_ALWAYS)
    board.Add(z)


def finish():
    board = pcbnew.LoadBoard(PCB)
    if os.path.exists(SES):
        if not pcbnew.ImportSpecctraSES(board, SES):
            raise SystemExit("SES import failed")
    gnd = board.FindNet("GND")
    zone(board, pcbnew.F_Cu, gnd)
    zone(board, pcbnew.B_Cu, gnd)
    pcbnew.ZONE_FILLER(board).Fill(board.Zones())
    board.Save(PCB)
    print("routed + filled -> %s" % PCB)


if __name__ == "__main__":
    {"place": place, "finish": finish}[sys.argv[1]]()
