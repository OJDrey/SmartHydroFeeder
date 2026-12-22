"""Генератор дипломної плати SmartHydroFeeder для KiCad 10 (двошарова, вивідний монтаж).

З'єднання відповідають схемі Е3 (hardware/kicad/smarthydrofeeder.kicad_sch) і src/config.h.
Запуск: <KiCad>/bin/python.exe gen_pcb.py      УВАГА: перезаписує smarthydrofeeder-pcb.kicad_pcb

Після зміни плати оновити й решту файлів (kicad-cli):
  pcb drc --severity-all smarthydrofeeder-pcb.kicad_pcb
  pcb export gerbers --layers F.Cu,B.Cu,F.Mask,B.Mask,F.SilkS,B.SilkS,Edge.Cuts -o gerber/ smarthydrofeeder-pcb.kicad_pcb
  pcb export drill --excellon-separate-th -o gerber/ smarthydrofeeder-pcb.kicad_pcb
Вміст gerber/ запакувати в smarthydrofeeder-pcb-gerber.zip; bom.csv правити вручну.
"""
import heapq
import math
import os

import numpy as np
import pcbnew
from pcbnew import FromMM, ToMM, VECTOR2I

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(HERE, "smarthydrofeeder-pcb.kicad_pcb")
LIB = None
for base in (os.environ.get("KICAD10_FOOTPRINT_DIR"),
             os.path.join(os.environ["LOCALAPPDATA"], "Programs/KiCad/10.0/share/kicad/footprints"),
             "C:/Program Files/KiCad/10.0/share/kicad/footprints"):
    if base and os.path.isdir(base):
        LIB = base
        break

W, H = 100.0, 80.0
CLR = 0.3
EDGE = 0.6
VIA_D, VIA_H = 0.8, 0.4

R = ("Resistor_THT", "R_Axial_DIN0207_L6.3mm_D2.5mm_P10.16mm_Horizontal")
D = ("Diode_THT", "D_DO-41_SOD81_P10.16mm_Horizontal")
C = ("Capacitor_THT", "C_Disc_D5.0mm_W2.5mm_P5.00mm")
XH2 = ("Connector_JST", "JST_XH_B2B-XH-A_1x02_P2.50mm_Vertical")
XH4 = ("Connector_JST", "JST_XH_B4B-XH-A_1x04_P2.50mm_Vertical")
SOCK = ("Connector_PinSocket_2.54mm", "PinSocket_1x19_P2.54mm_Vertical")

# 38-контактна ESP32 DevKitC, антеною вниз, USB вгору. Контакт 1 обох гребінок унизу
ESP_3V3 = ["3V3", "EN", "VP", "VN", "34", "35", "32", "33", "25", "26", "27", "14", "12", "GND", "13", "D2", "D3", "CMD", "5V"]
ESP_GND = ["GND", "23", "22", "TX", "RX", "21", "GND", "19", "18", "5", "17", "16", "4", "0", "2", "15", "D1", "D0", "CLK"]
GPIO_NET = {"3V3": "+3V3", "5V": "+5V", "GND": "GND", "34": "FLOAT", "33": "PUMP_CTL", "25": "BUTTON",
            "26": "SDA", "27": "SCL", "23": "HX711_SCK", "19": "HX711_DT", "4": "BUZZER_CTL"}


def esp(names):
    return {str(i + 1): GPIO_NET.get(n) for i, n in enumerate(names)}


# поз. позначення: (корпус, номінал, x, y контакту 1, кут, {контакт: коло})
PARTS = {
    "A1.1": (SOCK, "ESP32 DevKitC", 62.70, 52.72, 180, esp(ESP_3V3)),
    "A1.2": (SOCK, "ESP32 DevKitC", 37.30, 52.72, 180, esp(ESP_GND)),
    "X9": (("TerminalBlock_Phoenix", "TerminalBlock_Phoenix_MKDS-1,5-2-5.08_1x02_P5.08mm_Horizontal"), "5V 2A", 94.60, 20.00, 90, {"1": "VIN", "2": "GND"}),
    "VD2": (D, "1N5819", 76.00, 20.00, 0, {"1": "+5V", "2": "VIN"}),
    "C1": (("Capacitor_THT", "CP_Radial_D10.0mm_P5.00mm"), "470uF 16V", 71.50, 14.00, 90, {"1": "+5V", "2": "GND"}),
    "C2": (C, "100nF", 80.00, 12.00, 0, {"1": "+5V", "2": "GND"}),
    "VD1": (D, "1N5819", 76.00, 27.00, 0, {"1": "+5V", "2": "PUMP_N"}),
    "X3": (XH2, "PUMP", 95.00, 32.50, 90, {"1": "+5V", "2": "PUMP_N"}),
    "VT1": (("Package_TO_SOT_THT", "TO-220-3_Vertical"), "IRLZ44N", 82.00, 37.50, 0, {"1": "PUMP_G", "2": "PUMP_N", "3": "GND"}),
    "R1": (R, "220", 66.50, 38.00, 0, {"1": "PUMP_CTL", "2": "PUMP_G"}),
    "R2": (R, "10k", 80.00, 43.50, 0, {"1": "PUMP_G", "2": "GND"}),
    "X4": (XH2, "FLOAT", 95.00, 51.50, 90, {"1": "FLOAT", "2": "GND"}),
    "R3": (R, "10k", 69.00, 49.50, 0, {"1": "+3V3", "2": "FLOAT"}),
    "C3": (C, "100nF", 83.50, 49.50, 0, {"1": "FLOAT", "2": "GND"}),
    "X8": (XH2, "BTN EXT", 95.00, 62.50, 90, {"1": "BUTTON", "2": "GND"}),
    "SB1": (("Button_Switch_THT", "SW_PUSH_6mm"), "BUTTON", 78.00, 58.00, 0, {"1": "BUTTON", "2": "GND"}),
    "X5": (XH4, "OLED", 56.00, 75.50, 0, {"1": "GND", "2": "+3V3", "3": "SCL", "4": "SDA"}),
    "X6": (XH4, "HX711", 5.00, 38.00, 270, {"1": "GND", "2": "HX711_DT", "3": "HX711_SCK", "4": "+3V3"}),
    "X7": (XH2, "BUZZER", 5.00, 20.00, 270, {"1": "+5V", "2": "BUZ_N"}),
    # S8050 у корпусі TO-92: 1 - емітер, 2 - база, 3 - колектор
    "VT2": (("Package_TO_SOT_THT", "TO-92_Inline_Wide"), "S8050", 14.00, 27.00, 0, {"1": "GND", "2": "BUZ_B", "3": "BUZ_N"}),
    "R4": (R, "1k", 31.50, 22.00, 180, {"1": "BUZZER_CTL", "2": "BUZ_B"}),
}
HOLES = [(4.5, 4.5), (W - 4.5, 4.5), (4.5, H - 4.5), (W - 4.5, H - 4.5)]
WIDTH = {"+5V": 1.5, "VIN": 1.5, "PUMP_N": 1.5, "+3V3": 0.6}
ORDER = ["VIN", "PUMP_N", "+5V", "PUMP_G", "PUMP_CTL", "FLOAT", "BUZ_B", "BUZ_N", "BUZZER_CTL",
         "HX711_DT", "HX711_SCK", "BUTTON", "SCL", "SDA", "+3V3"]
# (текст, x, y, розмір, кут, вирівнювання)
TEXTS = [
    ("SmartHydroFeeder v2.0", 50, 65, 2.0, 0), 
    ("ESP32 DevKitC", 50, 34, 1.6, 0), ("38 pin, 25.4 mm", 50, 37, 1.2, 0), ("USB ^", 50, 9, 1.6, 0),
    ("3V3", 58.6, 52.72, 1.0, 0), ("5V", 59.2, 7.0, 1.0, 0), ("GND", 41.4, 52.72, 1.0, 0), ("CLK", 41.4, 7.0, 1.0, 0),
    ("5V IN", 85.4, 15.4, 1.2, 0), ("+", 88.4, 22.3, 1.4, 0), ("-", 88.4, 13.4, 1.4, 0),
    ("PUMP", 89.0, 30.6, 1.2, 0), ("+", 91.2, 32.6, 1.2, 0),
    ("FLOAT", 95.5, 45.2, 1.2, 0), ("BTN", 95.5, 56.2, 1.2, 0),
    ("OLED", 50.0, 75.5, 1.2, 0), ("GND", 55.6, 70.9, 0.8, 90), ("3V3", 58.4, 70.9, 0.8, 90), ("SCL", 61.0, 70.9, 0.8, 90), ("SDA", 63.6, 70.9, 0.8, 90),
    ("HX711", 5.5, 34.2, 1.2, 0), ("GND", 9.6, 38.0, 0.8, 0), ("DT", 9.6, 40.5, 0.8, 0), ("SCK", 9.6, 43.0, 0.8, 0), ("3V3", 9.6, 45.5, 0.8, 0),
    ("BUZZER", 6.5, 16.2, 1.2, 0), ("+", 8.6, 20.0, 1.2, 0),
]

mm = lambda x, y: VECTOR2I(FromMM(x), FromMM(y))
board = pcbnew.BOARD()
ds = board.GetDesignSettings()
ds.m_TrackMinWidth = FromMM(0.25)
ds.m_CopperEdgeClearance = FromMM(0.5)
nets = {}


def net(name):
    if name not in nets:
        nets[name] = pcbnew.NETINFO_ITEM(board, name)
        board.Add(nets[name])
    return nets[name]


for ref, ((lib, name), value, x, y, rot, pins) in PARTS.items():
    fp = pcbnew.FootprintLoad(os.path.join(LIB, lib + ".pretty"), name)
    assert fp, (lib, name)
    fp.SetReference(ref.replace("A1.", "A1-"))
    fp.SetValue(value)
    board.Add(fp)
    fp.SetOrientationDegrees(rot)
    p1 = next(p for p in fp.Pads() if p.GetNumber() == "1")
    d = p1.GetPosition() - fp.GetPosition()
    fp.SetPosition(mm(x, y) - d)
    for p in fp.Pads():
        n = pins.get(p.GetNumber())
        if n:
            p.SetNet(net(n))
    fp.Value().SetLayer(pcbnew.F_Fab)
    r = fp.Reference()
    r.SetTextSize(mm(1.0, 1.0)); r.SetTextThickness(FromMM(0.15)); r.SetTextAngleDegrees(0)

for i, (x, y) in enumerate(HOLES, 1):
    fp = pcbnew.FootprintLoad(os.path.join(LIB, "MountingHole.pretty"), "MountingHole_3.2mm_M3")
    fp.SetReference(f"H{i}"); fp.SetValue("M3"); fp.Reference().SetVisible(False)
    fp.SetPosition(mm(x, y)); board.Add(fp)

# позначення деталей там, де не заважають контактам і написам
REF_AT = {"A1-1": (62.7, 56.0), "A1-2": (37.3, 56.0), "X9": (94.6, 9.9), "VD2": (81.1, 17.6), "C1": (77.6, 9.0), "C2": (82.5, 9.7),
          "VD1": (81.1, 24.5), "X3": (89.6, 28.5), "VT1": (84.5, 31.7), "R1": (71.6, 35.6), "R2": (85.1, 41.3), "X4": (90.3, 52.4),
          "R3": (74.1, 47.1), "C3": (86.0, 47.1), "X8": (90.3, 63.4), "SB1": (81.2, 55.4), "X5": (50.0, 77.6), "X6": (5.5, 49.0),
          "X7": (6.5, 26.0), "VT2": (16.5, 30.6), "R4": (26.4, 19.6)}
for fp in board.GetFootprints():
    if fp.GetReference() in REF_AT:
        fp.Reference().SetPosition(mm(*REF_AT[fp.GetReference()]))

for t, x, y, s, a in TEXTS:
    o = pcbnew.PCB_TEXT(board)
    o.SetText(t); o.SetLayer(pcbnew.F_SilkS); o.SetPosition(mm(x, y))
    o.SetTextSize(mm(s, s)); o.SetTextThickness(FromMM(max(0.15, s * 0.14))); o.SetTextAngleDegrees(a)
    board.Add(o)

rect = pcbnew.PCB_SHAPE(board, pcbnew.SHAPE_T_RECT)
rect.SetStart(mm(0, 0)); rect.SetEnd(mm(W, H)); rect.SetLayer(pcbnew.Edge_Cuts); rect.SetWidth(FromMM(0.1))
board.Add(rect)

# ------------------------------------------------------------------ трасування (A* по сітці)
G = 0.25
nx, ny = int(W / G) + 1, int(H / G) + 1
X, Y = np.meshgrid(np.arange(nx) * G, np.arange(ny) * G, indexing="ij")
pads, shapes = [], []  # shapes: (коло, шари, відстань до міді)


def d_rect(cx, cy, w, h):
    return np.hypot(np.maximum(abs(X - cx) - w / 2, 0), np.maximum(abs(Y - cy) - h / 2, 0))


def d_seg(a, b):
    ax, ay = a; bx, by = b
    L = (bx - ax) ** 2 + (by - ay) ** 2
    t = 0 if L == 0 else np.clip(((X - ax) * (bx - ax) + (Y - ay) * (by - ay)) / L, 0, 1)
    return np.hypot(X - ax - t * (bx - ax), Y - ay - t * (by - ay))


for p in board.GetPads():
    bb = p.GetBoundingBox(); c = p.GetPosition()
    if p.GetAttribute() == pcbnew.PAD_ATTRIB_NPTH:
        shapes.append((None, (0, 1), d_seg((ToMM(c.x),) * 1 + (ToMM(c.y),), (ToMM(c.x), ToMM(c.y))) - 3.2)); continue
    shapes.append((p.GetNetname() or f"nc{len(shapes)}", (0, 1), d_rect(ToMM(c.x), ToMM(c.y), ToMM(bb.GetWidth()), ToMM(bb.GetHeight()))))
    pads.append((p.GetNetname(), ToMM(c.x), ToMM(c.y)))
edge = np.minimum(np.minimum(X, W - X), np.minimum(Y, H - Y))
LAYER = (pcbnew.F_Cu, pcbnew.B_Cu)
MOVES = [(1, 0), (-1, 0), (0, 1), (0, -1), (1, 1), (1, -1), (-1, 1), (-1, -1)]


def add_track(a, b, layer, w, n):
    if math.dist(a, b) < 1e-4:
        return
    t = pcbnew.PCB_TRACK(board); t.SetStart(mm(*a)); t.SetEnd(mm(*b)); t.SetLayer(LAYER[layer]); t.SetWidth(FromMM(w)); t.SetNet(net(n)); board.Add(t)
    shapes.append((n, (layer,), d_seg(a, b) - w / 2))


def route(n):
    w = WIDTH.get(n, 0.4)
    free = []
    for l in (0, 1):
        m = edge >= EDGE + w / 2
        for sn, ls, d in shapes:
            if sn != n and l in ls:
                m = m & (d >= w / 2 + CLR)
        free.append(m)
    via_ok = edge >= EDGE + VIA_D / 2
    for sn, ls, d in shapes:
        via_ok = via_ok & (d >= VIA_D / 2 + (CLR if sn != n else 0.0))
    cell = lambda x, y: (int(round(x / G)), int(round(y / G)))
    todo = [(x, y) for pn, x, y in pads if pn == n]
    first = todo.pop(0)
    exact = {cell(*first): first}
    tree = {(l,) + cell(*first) for l in (0, 1)}
    for l in (0, 1):
        free[l][cell(*first)] = True
    while todo:
        goals = {cell(*t): t for t in todo}
        for g in goals:
            for l in (0, 1):
                free[l][g] = True
        gl = list(goals)
        h = lambda i, j: min(max(abs(i - a), abs(j - b)) + 0.4142 * min(abs(i - a), abs(j - b)) for a, b in gl)
        best, prev, pq = {}, {}, []
        for s in tree:
            best[s] = 0; heapq.heappush(pq, (h(s[1], s[2]), 0, s, None))
        end = None
        while pq:
            _, g, s, dr = heapq.heappop(pq)
            if g > best.get(s, 1e9) + 1e-9:
                continue
            l, i, j = s
            if (i, j) in goals:
                end = s; break
            for k, (a, b) in enumerate(MOVES):
                q = (l, i + a, j + b)
                if not (0 <= q[1] < nx and 0 <= q[2] < ny) or not free[l][q[1], q[2]]:
                    continue
                c = g + (1.4142 if a and b else 1) + (0.6 if dr is not None and dr != k else 0)
                if c < best.get(q, 1e9):
                    best[q] = c; prev[q] = s; heapq.heappush(pq, (c + h(q[1], q[2]), c, q, k))
            q = (1 - l, i, j)
            if via_ok[i, j] and free[1 - l][i, j]:
                c = g + 12
                if c < best.get(q, 1e9):
                    best[q] = c; prev[q] = s; heapq.heappush(pq, (c + h(i, j), c, q, None))
        assert end, f"не вдалося розвести {n} до {gl}"
        path = [end]
        while path[-1] in prev:
            path.append(prev[path[-1]])
        path.reverse()
        t = goals[end[1:]]
        exact[end[1:]] = t; todo.remove(t)
        pt = lambda s: (s[1] * G, s[2] * G)
        i = 0
        while i < len(path) - 1:
            a, b = path[i], path[i + 1]
            if a[0] != b[0]:
                if a[1:] not in exact:
                    v = pcbnew.PCB_VIA(board); v.SetPosition(mm(*pt(a))); v.SetWidth(FromMM(VIA_D)); v.SetDrill(FromMM(VIA_H)); v.SetNet(net(n)); board.Add(v)
                    shapes.append((n, (0, 1), d_seg(pt(a), pt(a)) - VIA_D / 2))
                i += 1; continue
            k = i + 1
            step = (b[1] - a[1], b[2] - a[2])
            while k < len(path) - 1 and path[k + 1][0] == a[0] and (path[k + 1][1] - path[k][1], path[k + 1][2] - path[k][2]) == step:
                k += 1
            add_track(pt(a), pt(path[k]), a[0], w, n); i = k
        for s in (path[0], path[-1]):   # коротка перемичка від сітки до центра контакту
            if s[1:] in exact:
                for l in {q[0] for q in path if q[1:] == s[1:]}:
                    add_track(pt(s), exact[s[1:]], l, w, n)
        tree |= set(path) | {(1 - end[0],) + end[1:]}


for n in ORDER:
    route(n)
missing = {n for n, _, _ in pads if n} - set(ORDER) - {"GND"}
assert not missing, missing

for layer in LAYER:
    z = pcbnew.ZONE(board); z.SetLayer(layer); z.SetNet(net("GND"))
    o = z.Outline(); o.NewOutline()
    for x, y in ((0.6, 0.6), (W - 0.6, 0.6), (W - 0.6, H - 0.6), (0.6, H - 0.6)):
        o.Append(FromMM(x), FromMM(y))
    z.SetLocalClearance(FromMM(0.3)); z.SetMinThickness(FromMM(0.3))
    z.SetThermalReliefGap(FromMM(0.4)); z.SetThermalReliefSpokeWidth(FromMM(0.8))
    z.SetIslandRemovalMode(pcbnew.ISLAND_REMOVAL_MODE_ALWAYS)
    board.Add(z)
board.BuildConnectivity()
pcbnew.ZONE_FILLER(board).Fill(board.Zones())
pcbnew.SaveBoard(OUT, board)
print("доріжок:", len([t for t in board.GetTracks() if t.Type() == pcbnew.PCB_TRACE_T]), "переходів:", len([t for t in board.GetTracks() if t.Type() == pcbnew.PCB_VIA_T]))
