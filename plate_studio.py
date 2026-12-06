"""PLATEBERT Studio: virtual module for the neural plate resonator.

The left side mirrors the hardware panel (jacks, Trill touch area, 4 LEDs, 4 buttons).
The touch area shows the plate while it rings. The right side shows the modal analysis,
the button/LED mapping editor, the virtual CV sources and the base parameter values.

Run:  python plate_studio.py
Keys: 1-4 = panel buttons (hold for combinations), space = GATE.
Touch area: click = strike there, shift-click = pickup L, option/alt-click = pickup R.

DSP is the same as filter_resonator_plate_nn_v15.py (Poirot et al. 2023 coupled filter bank).
"""

import os

# one BLAS/OpenMP thread: the GUI math is small, and spinning worker threads steal CPU from the audio thread
for _var in ("OMP_NUM_THREADS", "MKL_NUM_THREADS", "OPENBLAS_NUM_THREADS", "VECLIB_MAXIMUM_THREADS"):
    os.environ.setdefault(_var, "1")

import collections
import json
import math
import sys
import threading
import time
from pathlib import Path

import numpy as np
import sounddevice as sd
import torch
from numba import njit
from skimage.measure import points_in_poly

import tkinter as tk
from tkinter import messagebox, ttk

import matplotlib
matplotlib.use("TkAgg")
from matplotlib import colormaps
from matplotlib.backends.backend_tkagg import FigureCanvasTkAgg
from matplotlib.collections import LineCollection
from matplotlib.figure import Figure
from PIL import Image, ImageTk

from neural.model import PlateNet
from neural.shapes import make_morph_contour

torch.set_num_threads(2)

HERE = Path(__file__).parent
MAPPING_FILE = HERE / "plate_studio_mapping.json"

FS = 48000.0
N_MODES = 256
MAX_STATE_MAG = 10.0
COUPLING_SPAN = 5.0
H_PLATE = 0.01

GRID = 64              # plate field resolution for the display
TICK_MS = 40           # GUI refresh period
HIST = 125             # columns of the mode energy history (~5 s)
SCOPE_LEN = 2048
SLOWMO_MS, SLOWMO_STEP = 40.0, 4   # slow motion: first 40 ms, one frame every 4 samples

# key: (label, min, max, log scale, default)
PARAMS = {
    "size":    ("Size", 0.1, 3.0, False, 1.0),
    "aspect":  ("Aspect", 0.5, 4.0, False, 1.0),
    "morph":   ("Morph", 0.0, 1.0, False, 0.0),
    "alpha_g": ("Dämpfung α_g", 0.0, 5.0, False, 0.3322),
    "alpha_r": ("Dämpfungs-Tilt α_r", 1e-5, 1e-2, True, 4e-5),
    "tau":     ("Schwelle τ", 1e-4, 2.0, True, 1.0),
    "eta":     ("Kopplung η", 0.0, 0.8, False, 0.01),
    "lamb":    ("Nichtlinearität λ", 1e-4, 1.0, True, 0.01),
    "D":       ("Biegesteifigkeit D", 1830.0, 183000.0, True, 18300.0),
    "rho":     ("Dichte ρ", 780.0, 78000.0, True, 7800.0),
    "N_ex":    ("Anschlaglänge", 2.0, 192.0, False, 192.0),
    "A":       ("Anschlagstärke", 0.0, 2.0, False, 0.5),
    "modes":   ("Modi", 1.0, 256.0, False, 256.0),
}
# control-only parameters (sequencer and modulation), also assignable to buttons/LEDs
CTRL_PARAMS = {
    "bpm":         ("Tempo (BPM, 1 Schritt = 1 Viertel)", 20.0, 300.0, False, 120.0),
    "lfo1_rate":   ("LFO 1 Rate (Hz)", 0.02, 20.0, True, 0.5),
    "lfo1_depth":  ("LFO 1 Tiefe", -1.0, 1.0, False, 1.0),
    "lfo2_rate":   ("LFO 2 Rate (Hz)", 0.02, 20.0, True, 2.0),
    "lfo2_depth":  ("LFO 2 Tiefe", -1.0, 1.0, False, 1.0),
    "env1_attack": ("Env 1 Attack (ms)", 1.0, 2000.0, True, 5.0),
    "env1_decay":  ("Env 1 Decay (ms)", 10.0, 5000.0, True, 400.0),
    "env1_amount": ("Env 1 Menge", -1.0, 1.0, False, 1.0),
    "env2_attack": ("Env 2 Attack (ms)", 1.0, 2000.0, True, 5.0),
    "env2_decay":  ("Env 2 Decay (ms)", 10.0, 5000.0, True, 1500.0),
    "env2_amount": ("Env 2 Menge", -1.0, 1.0, False, 1.0),
    "out_db":      ("Ausgangspegel (dB, nur Studio)", -12.0, 36.0, False, 18.0),
}
ALL_PARAMS = {**PARAMS, **CTRL_PARAMS}
AUDIO_ONLY = {"N_ex", "A"}
SEQ_STEPS = 4
CLOCK_TIMEOUT = 2.0   # s without CLOCK pulses -> sequencer back on its own tempo (as on the Seed)
LFO_WAVES = ["Sinus", "Dreieck", "Rechteck", "Sample & Hold"]

# modulation matrix: rows = sources (same order as the firmware), columns = engine parameters.
# amount +-1: CV (+-5 V) and LFOs move the target by +- half its range, envelopes by the full range.
MOD_SOURCES = {"cv:size": "CV SIZE", "cv:aspect": "CV ASP", "cv:alpha_g": "CV ALPHA G",
               "cv:alpha_r": "CV ALPHA R", "cv:D": "CV D", "cv:rho": "CV Rho", "cv:N_ex": "CV EXC L.",
               "lfo1": "LFO 1", "lfo2": "LFO 2", "env1": "Env 1", "env2": "Env 2"}
MOD_SCALE = {"lfo1": 0.5, "lfo2": 0.5, "env1": 1.0, "env2": 1.0}  # cv: 0.5
MATRIX_SHORT = {"size": "Size", "aspect": "Asp", "morph": "Morph", "alpha_g": "α_g", "alpha_r": "α_r",
                "tau": "τ", "eta": "η", "lamb": "λ", "D": "D", "rho": "ρ", "N_ex": "Länge",
                "A": "Stärke", "modes": "Modi"}


def default_matrix():
    """Each CV jack on its own parameter (the panel labels), LFOs and envelopes unassigned."""
    return {src: ({src[3:]: 1.0} if src.startswith("cv:") and src[3:] in MATRIX_SHORT else {})
            for src in MOD_SOURCES}
LIMIT_CEILING = 0.89   # z-plane limiter ceiling (-1 dBFS)
CHUNK = 48             # render/limiter block (1 ms, as on the Seed); the limiter delays by one
DEFAULT_POINTS = {"e": (-0.3, 0.3), "l": (0.3, 0.3), "r": (0.4, -0.4)}


def to_norm(key, v):
    _, lo, hi, log, _ = ALL_PARAMS[key]
    if log:
        return (math.log(max(v, lo)) - math.log(lo)) / (math.log(hi) - math.log(lo))
    return (v - lo) / (hi - lo)


def from_norm(key, t):
    _, lo, hi, log, _ = ALL_PARAMS[key]
    t = min(max(t, 0.0), 1.0)
    v = math.exp(math.log(lo) + t * (math.log(hi) - math.log(lo))) if log else lo + t * (hi - lo)
    return float(round(v)) if key == "modes" else v


def fmt(v):
    return f"{v:.0f}" if abs(v) >= 100 else f"{v:.3g}"


###############
# DSP (as v15) #
###############

def distribution_matrix(freqs, eta, lamb):
    gaps = np.diff(freqs)
    valid = gaps[gaps > 1e-12]
    spacing = np.median(valid) if len(valid) else 1.0
    a = np.maximum(1.0 - np.abs(freqs[:, None] - freqs[None, :]) / (COUPLING_SPAN * spacing), 0.0)
    denom = a.sum(axis=0, keepdims=True)
    denom[denom == 0.0] = 1.0
    M = eta * lamb * a / denom - lamb * np.eye(len(freqs))
    return np.ascontiguousarray(M, dtype=np.float64)


def excitation(pos, gains, n_ex, amp):
    u = np.zeros(len(pos))
    inside = (pos >= 0) & (pos < n_ex)
    u[inside] = amp * 2.0 / n_ex * np.sin(np.pi * pos[inside] / n_ex) ** 2
    return np.ascontiguousarray(gains[:, None] * u[None, :])


@njit(cache=True, fastmath=True, nogil=True)
def process_block(states, Z, M, u, left, right, tau, max_state_mag, out):
    n = len(states)
    rectified = np.empty(n)
    T = np.empty(n)
    for i in range(u.shape[1]):
        for k in range(n):
            zr, zi = states[k].real, states[k].imag
            r = 0.5 * (zr * zr + zi * zi) - tau
            rectified[k] = r if r > 0.0 else 0.0
        for k in range(n):
            acc = 0.0
            for j in range(n):
                acc += M[k, j] * rectified[j]
            T[k] = acc
        for k in range(n):
            zr, zi = states[k].real, states[k].imag
            mag2 = zr * zr + zi * zi
            if mag2 < 1e-20:
                new_z = np.sqrt(max(2.0 * T[k], 0.0)) * Z[k] + u[k, i]
            else:
                scale2 = max(1.0 + 2.0 * T[k] / mag2, 0.0)
                new_z = np.sqrt(scale2) * Z[k] * states[k] + u[k, i]
            mag = np.sqrt(new_z.real ** 2 + new_z.imag ** 2)
            if mag > max_state_mag:
                new_z *= max_state_mag * np.tanh(mag / max_state_mag) / mag
            states[k] = new_z
        l = r = 0.0
        for k in range(n):
            value = states[k].imag
            l += left[k] * value
            r += right[k] * value
        out[i, 0], out[i, 1] = l, r


class Engine:
    """Plate model + filter bank. The GUI writes `p`/points via update(), the audio thread reads them."""

    def __init__(self):
        self.net = PlateNet(n_modes=N_MODES)
        self.net.load_state_dict(torch.load(HERE / "models" / "plate_nn.pt",
                                            map_location="cpu", weights_only=True))
        self.net.eval()

        self.p = {k: v[4] for k, v in PARAMS.items()}
        self.eff_points = dict(DEFAULT_POINTS)
        self.states = np.zeros(N_MODES, dtype=np.complex128)
        self.pos = 0
        self.impacts = []          # running strikes: [start sample, amplitude, length, bound]
        self.trigger_pending = 0
        self.trig_count = 0        # every strike (touch, gate, button, sequencer)
        self.clear_request = False
        self.limit = LIMIT_CEILING
        self.out_db = 18.0         # output level; the limiter keeps it from clipping
        self.fifo = np.zeros((0, 2))     # rendered, limited samples waiting for the sound card
        self.delay = np.zeros((CHUNK, 2))  # limiter look-ahead: the block rendered last
        self.lim_gain = 1.0        # smallest limiter gain since the GUI last read it

        self.seq_running = False
        self.seq_restart = False
        self.seq_steps = [True] * SEQ_STEPS
        self.seq_step = 0
        self.seq_current = -1
        self.seq_next = 0.0
        self.seq_bpm = 120.0
        self.clock_pending = 0      # CLOCK pulses since the last chunk
        self.clock_age = 1e12       # samples since the last CLOCK pulse
        self.seq_ext = False        # sequencer follows the CLOCK jack

        self.scope = np.zeros((SCOPE_LEN, 2))
        self.peak = np.zeros(2)
        self.load = 0.0

        self.in_stream = None
        self.in_chunks = collections.deque()
        self.in_rest = np.zeros(0)
        self.in_level = 0.0
        self.exc_gain = 0.05

        self._geom_key = self._rt_key = None
        self.update(self.p, DEFAULT_POINTS)

        _, Z, M, strike, left, right = self.runtime
        process_block(np.zeros(len(Z), np.complex128), Z, M, np.zeros((len(Z), 4)),
                      left, right, 1.0, MAX_STATE_MAG, np.zeros((4, 2)))

    # model ---------------------------------------------------------------
    @torch.no_grad()
    def _set_geometry(self, morph, aspect):
        g = torch.tensor([[morph, aspect]], dtype=torch.float32)
        self.zg = self.net.encode_geometry(g)
        self.mu = torch.exp(self.net.predict_log_factors(self.zg))[0].numpy().astype(np.float64)
        contour = make_morph_contour(morph, aspect)
        xs = np.linspace(-1, 1, GRID)
        X, Y = np.meshgrid(xs, xs)
        pts = np.column_stack((X.ravel(), Y.ravel()))
        mask = points_in_poly(pts, contour).reshape(GRID, GRID)
        inside = torch.tensor(pts[mask.ravel()], dtype=torch.float32)[None]
        phi = np.ascontiguousarray(self.net.predict_gains(self.zg, inside)[0].numpy(), np.float32)
        # one tuple, swapped at once: the GUI thread reads it while the control thread rebuilds
        self.geo = (mask, phi, phi ** 2, contour)
        self.mask, self.phi, self.phi2, self.contour = self.geo

    def inside(self, x, y):
        """Pull a point toward the centre until it lies on the plate."""
        for s in np.linspace(1.0, 0.0, 21):
            if points_in_poly(np.array([[s * x, s * y]]), self.contour)[0]:
                return (float(s * x), float(s * y))
        return (0.0, 0.0)

    @torch.no_grad()
    def _build_runtime(self, p, pts):
        P = torch.tensor([[pts["e"], pts["l"], pts["r"]]], dtype=torch.float32)
        gains = self.net.predict_gains(self.zg, P)[0].numpy().astype(np.float64)
        n = int(p["modes"])
        freqs = (self.mu * np.sqrt(p["D"] / (p["rho"] * H_PLATE)) / (2 * np.pi * p["size"] ** 2))[:n]
        alphas = np.exp(np.minimum(p["alpha_g"] + p["alpha_r"] * freqs, 700.0))
        Z = np.exp(-alphas / FS) * np.exp(1j * 2 * np.pi * freqs / FS)
        c = np.ascontiguousarray
        self.runtime = (freqs, c(Z, np.complex128), distribution_matrix(freqs, p["eta"], p["lamb"]),
                        c(gains[0, :n]), c(gains[1, :n]), c(gains[2, :n]))

    def update(self, p, points):
        """Apply effective parameters. Returns True if the sound-defining runtime changed."""
        geom = (p["morph"], p["aspect"])
        if geom != self._geom_key:
            self._set_geometry(*geom)
            self._geom_key = geom
        pts = {k: self.inside(*v) for k, v in points.items()}
        key = tuple(p[k] for k in PARAMS if k not in AUDIO_ONLY) + sum(pts.values(), ())
        changed = key != self._rt_key
        if changed:
            if self._rt_key is not None and int(p["modes"]) != int(self.p["modes"]):
                self.clear_request = True
            self._build_runtime(p, pts)
            self._rt_key = key
        self.eff_points = pts
        self.p = p
        return changed

    # control -------------------------------------------------------------
    def strike(self):
        self.trigger_pending += 1

    def silence(self):
        self.impacts = []
        self.clear_request = True

    def seq_start(self):
        self.seq_restart = True
        self.seq_running = True

    def clock_pulse(self):
        """CLOCK jack: one sequencer step per pulse while pulses keep coming."""
        self.clock_pending += 1

    def _seq_step(self, at):
        s = self.seq_step
        self.seq_current = s
        if self.seq_steps[s]:
            self._add_impact(at)
        self.seq_step = (s + 1) % SEQ_STEPS

    def seq_stop(self):
        self.seq_running = False
        self.seq_current = -1

    def out_gain(self, n):
        return 10 ** (self.out_db / 20) / np.sqrt(n)

    def _add_impact(self, start):
        p = self.p
        self.impacts = (self.impacts + [[float(start), float(p["A"]), float(p["N_ex"])]])[-4:]
        self.trig_count += 1

    def set_input(self, on):
        if self.in_stream is not None:
            self.in_stream.stop()
            self.in_stream.close()
            self.in_stream = None
        if on:
            def cb(indata, frames, t, status):
                self.in_chunks.append(indata[:, 0].astype(np.float64))
                while len(self.in_chunks) > 64:
                    self.in_chunks.popleft()
            self.in_chunks.clear()
            self.in_rest = np.zeros(0)
            self.in_stream = sd.InputStream(channels=1, samplerate=int(FS), callback=cb)
            self.in_stream.start()

    def _input(self, frames):
        if self.in_stream is None:
            return None
        parts, have = [self.in_rest], len(self.in_rest)
        while have < frames and self.in_chunks:
            c = self.in_chunks.popleft()
            parts.append(c)
            have += len(c)
        data = np.concatenate(parts)
        if have < frames:
            self.in_rest = np.zeros(0)
            data = np.pad(data, (0, frames - have))
        else:
            self.in_rest = data[frames:][-4 * frames:]
            data = data[:frames]
        self.in_level = max(self.in_level * 0.9, float(np.abs(data).max(initial=0.0)))
        return data

    # audio ---------------------------------------------------------------
    def callback(self, outdata, frames, time_info, status):
        t0 = time.perf_counter()
        while len(self.fifo) < frames:
            self.fifo = np.concatenate((self.fifo, self._render_chunk()))
        out, self.fifo = self.fifo[:frames], self.fifo[frames:]
        outdata[:] = out
        self.scope = np.concatenate((self.scope, out))[-SCOPE_LEN:]
        self.peak = np.maximum(self.peak, np.abs(out).max(axis=0))
        self.load = 0.9 * self.load + 0.1 * (time.perf_counter() - t0) / (frames / FS)

    def _render_chunk(self):
        """One CHUNK through the filter bank + z-plane limiter. `pos` counts rendered samples."""
        K = CHUNK
        if self.clear_request:
            self.states[:] = 0.0
            self.clear_request = False
        if self.trigger_pending:
            self.trigger_pending = 0
            self._add_impact(self.pos)
        pulses, self.clock_pending = self.clock_pending, 0
        self.clock_age = 0.0 if pulses else self.clock_age + K
        self.seq_ext = self.clock_age < CLOCK_TIMEOUT * FS
        if self.seq_running:
            if self.seq_restart:
                self.seq_restart = False
                self.seq_step = 0
                self.seq_next = float(self.pos)
            if self.seq_ext:
                for _ in range(pulses):
                    self._seq_step(self.pos)
                self.seq_next = float(self.pos + K)  # own tempo resumes when the clock stops
            else:
                per_step = FS * 60.0 / max(self.seq_bpm, 1.0)
                while self.seq_next < self.pos + K:
                    self._seq_step(int(self.seq_next))  # sample-accurate inside the chunk
                    self.seq_next += per_step

        freqs, Z, M, strike, left, right = self.runtime
        p, n = self.p, len(Z)
        u = np.zeros((n, K))
        self.impacts = [im for im in self.impacts if self.pos - im[0] < im[2]]
        for start, amp, length in self.impacts:
            u += excitation(self.pos - start + np.arange(K), strike, length, amp)
        x = self._input(K)
        if x is not None:
            u += strike[:, None] * (self.exc_gain * x)[None, :]

        raw = np.empty((K, 2))
        process_block(self.states[:n], Z, M, u, left, right, p["tau"], MAX_STATE_MAG, raw)
        self.pos += K
        raw = np.nan_to_num(raw * self.out_gain(n), nan=0.0, posinf=0.0, neginf=0.0)
        if self.limit <= 0:
            return np.clip(raw, -1.0, 1.0)

        # z-plane limiter with one chunk look-ahead: if this chunk would pass the ceiling, the
        # chunk before it (not yet played) fades smoothly to c, this one is scaled by c, and so
        # are all modal states. The energy is gone from the plate itself: no release, no pumping.
        peak = float(np.abs(raw).max())
        c = self.limit / peak if peak > self.limit else 1.0
        emit = self.delay
        if c < 1.0:
            emit = emit * (1.0 + (c - 1.0) * np.arange(1, K + 1) / K)[:, None]
            self.states[:n] *= c
            self.lim_gain = min(self.lim_gain, c)
        self.delay = raw * c
        return np.clip(emit, -1.0, 1.0)

    def slow_motion(self):
        """Simulate the first SLOWMO_MS after a strike from silence; returns plate fields per frame."""
        freqs, Z, M, strike, left, right = self.runtime
        p, n = self.p, len(Z)
        st = np.zeros(n, np.complex128)
        out = np.empty((SLOWMO_STEP, 2))
        frames = int(SLOWMO_MS * 1e-3 * FS) // SLOWMO_STEP
        rec = np.empty((frames, n))
        for f in range(frames):
            u = excitation(np.arange(f * SLOWMO_STEP, (f + 1) * SLOWMO_STEP), strike, p["N_ex"], p["A"])
            process_block(st, Z, M, u, left, right, p["tau"], MAX_STATE_MAG, out)
            rec[f] = st.imag
        mask, phi = self.geo[0], self.geo[1]
        field = (rec @ phi[:, :n].T.astype(np.float64)).astype(np.float32)
        s = np.percentile(np.abs(field), 99, axis=1)
        for i in range(1, len(s)):
            s[i] = max(s[i], s[i - 1] * 0.985)
        return field, np.maximum(s, 1e-12), SLOWMO_STEP / FS, mask.copy()


#################
# Panel layout  #
#################
# millimetres, measured from the Fusion panel (16 HP, 81.3 x 128.5 mm)

PANEL_W, PANEL_H = 81.3, 128.5
COLS = (13.7, 31.5, 49.4, 67.3)
ROWS = (6.4, 14.3, 22.4, 30.4)
JACK_R = 3.0
LABEL_DX = 8.9
TOUCH = (6.3, 36.0, 75.1)        # left, top, right (square)
LED_Y, LED_R = 110.7, 2.4
BTN_Y, BTN_R = 121.8, 3.8
HOLES = ((7.3, 3.0), (73.7, 3.0), (7.6, 125.8), (73.9, 125.8))

# key, label, column, row, kind
JACKS = [
    ("clock", "CLOCK", 0, 0, "clock"), ("env_out", "ENV\nOUT", 1, 0, "out_mod"), ("x_out", "X OUT", 2, 0, "out_cv"),
    ("out_l", "OUT L", 3, 0, "out_audio"),
    ("gate", "TRIG", 0, 1, "gate"), ("lfo_out", "LFO\nOUT", 1, 1, "out_mod"), ("y_out", "Y OUT", 2, 1, "out_cv"),
    ("out_r", "OUT R", 3, 1, "out_audio"),
    ("size", "SIZE", 0, 2, "cv"), ("alpha_g", "ALPHA\nG", 1, 2, "cv"), ("D", "D", 2, 2, "cv"),
    ("exc_in", "EXC IN", 3, 2, "audio_in"),
    ("aspect", "ASP", 0, 3, "cv"), ("alpha_r", "ALPHA\nR", 1, 3, "cv"), ("rho", "Rho", 2, 3, "cv"),
    ("N_ex", "EXC L.", 3, 3, "cv"),
]
CV_KEYS = [j[0] for j in JACKS if j[4] == "cv"]
# what ENV OUT / LFO OUT play (as pcfg::kEnvOutSource / kLfoOutSource in the firmware):
# LFO -1..1 -> +-5 V, envelope 0..1 -> 0..+5 V, raw (depth/amount only act on the matrix)
MOD_OUTS = {"env_out": "env1", "lfo_out": "lfo1"}
JACK_INFO = {
    "clock": "CLOCK: jeder Puls = ein Sequencer-Schritt (Klick = Puls), nach 2 s ohne Puls wieder eigenes Tempo", "x_out": "X OUT: Touch-Position X, 0–5 V",
    "y_out": "Y OUT: Touch-Position Y, 0–5 V", "out_l": "OUT L: Audio links", "out_r": "OUT R: Audio rechts",
    "gate": "TRIG: Anschlag bei steigender Flanke (Klick = Trigger)",
    "exc_in": "EXC IN: Audio als Anregung am Anschlagpunkt",
    "env_out": "ENV OUT: Envelope 1 als Spannung, 0 bis +5 V (Ausgang)",
    "lfo_out": "LFO OUT: LFO 1 als Spannung, −5 bis +5 V (Ausgang)",
}

TOUCH_TYPES = {"": "—", "param": "Parameter X/Y", "strike_pos": "Anschlagpunkt",
               "pickup_l": "Pickup L", "pickup_r": "Pickup R"}
TAP_ACTIONS = {"": "—", "strike": "Anschlagen", "seq_start": "Sequencer Start", "seq_stop": "Sequencer Stopp",
               "seq_toggle": "Sequencer Start/Stopp", "step_mode": "Step-Modus an/aus",
               "env": "Envelopes auslösen", "view": "Ansicht wechseln", "silence": "Stille",
               "slowmo": "Zeitlupe", "reset": "Parameter zurücksetzen"}
LED_MODES = {"seq": "Sequencer-Schritt (sonst Taste)", "button": "Taste (Zustand/Wert)",
             "strike": "Anschlag-Blitz", "level_l": "Pegel L", "level_r": "Pegel R",
             "nonlin": "Nichtlinearität (Modi > τ)", "lfo1": "LFO 1", "lfo2": "LFO 2",
             "env1": "Envelope 1", "env2": "Envelope 2"}
LED_MODES.update({f"param:{k}": f"Wert: {v[0]}" for k, v in ALL_PARAMS.items()})
VIEWS = {"live": "Schwingung", "energy": "Energie", "mode": "Einzelmode", "slowmo": "Zeitlupe"}

SHIFT, CTRL = 0x1, 0x4
ALT = 0x18 if sys.platform == "darwin" else (0x8 | 0x20000)


def default_mapping():
    # button 1 = start (far left), button 4 = stop (far right), 1+4 together = step mode.
    # In step mode a single button toggles its step.
    b = {
        frozenset({1}): {"touch": {"type": "param", "x": "morph", "y": "size"}, "tap": "seq_start"},
        frozenset({2}): {"touch": {"type": "param", "x": "alpha_r", "y": "alpha_g"}, "tap": "view"},
        frozenset({3}): {"touch": {"type": "param", "x": "eta", "y": "tau"}, "tap": "silence"},
        frozenset({4}): {"touch": {"type": "pickup_l"}, "tap": "seq_stop"},
        frozenset({1, 4}): {"touch": {"type": "param", "x": "bpm", "y": None}, "tap": "step_mode"},
        frozenset({3, 4}): {"touch": {"type": "pickup_r"}, "tap": ""},
        frozenset({1, 2}): {"touch": {"type": "param", "x": "N_ex", "y": "A"}, "tap": "strike"},
        frozenset({2, 3}): {"touch": {"type": "param", "x": "lamb", "y": "D"}, "tap": "slowmo"},
        frozenset({2, 4}): {"touch": {"type": "param", "x": "lfo1_rate", "y": "lfo1_depth"}, "tap": ""},
        frozenset({1, 3}): {"touch": {"type": "param", "x": "env1_decay", "y": "env1_amount"}, "tap": "env"},
        frozenset({1, 2, 3, 4}): {"touch": None, "tap": "reset"},
    }
    return b, ["seq"] * 4


def mapping_to_json(bindings, leds):
    rows = [{"buttons": sorted(k), "touch": v["touch"], "tap": v["tap"]}
            for k, v in sorted(bindings.items(), key=lambda kv: (len(kv[0]), sorted(kv[0])))]
    return {"version": 1, "bindings": rows, "leds": leds}


def mapping_from_json(data):
    bindings = {}
    for row in data.get("bindings", []):
        keys = frozenset(int(b) for b in row["buttons"] if 1 <= int(b) <= 4)
        t = row.get("touch")
        if t and (t.get("type") not in TOUCH_TYPES or any(t.get(a) and t[a] not in ALL_PARAMS for a in "xy")):
            t = None
        tap = row.get("tap") or ""
        if keys and (t or tap in TAP_ACTIONS and tap):
            bindings[keys] = {"touch": t, "tap": tap if tap in TAP_ACTIONS else ""}
    leds = [m if m in LED_MODES else "seq" for m in (data.get("leds", []) + ["seq"] * 4)[:4]]
    return bindings, leds


def describe_touch(t):
    if not t:
        return "—"
    if t["type"] == "param":
        parts = [f"{a.upper()}: {ALL_PARAMS[t[a]][0]}" for a in "xy" if t.get(a)]
        return " · ".join(parts) or "—"
    return TOUCH_TYPES[t["type"]]


##########
# GUI    #
##########

class App:
    def __init__(self, root, eng):
        self.root, self.eng = root, eng
        root.title("PLATEBERT Studio")
        self.t0 = time.perf_counter()

        self.base = {k: v[4] for k, v in ALL_PARAMS.items()}
        self.points = dict(DEFAULT_POINTS)
        self.lock = threading.RLock()
        self.mod = {"lfo1": {"wave": "Sinus"}, "lfo2": {"wave": "Dreieck"}}
        self.matrix = default_matrix()
        self.src_now = {src: 0.0 for src in MOD_SOURCES}
        self.lfo_phase = {"lfo1": 0.0, "lfo2": 0.0}
        self.lfo_sh = {"lfo1": 0.0, "lfo2": 0.0}
        self.mod_val = {"lfo1": 0.0, "lfo2": 0.0, "env1": 0.0, "env2": 0.0}
        self.env_start = {"env1": None, "env2": None}
        self.env_from = {"env1": 0.0, "env2": 0.0}
        self.seen_trig = 0
        self.last_ctrl = time.perf_counter()
        self.step_mode = False
        self.lim_db = 0.0
        self.sliders = []
        self.cv = {k: {"src": "—", "volts": 0.0, "rate": 0.5} for k in CV_KEYS}
        self.cv_now = {k: 0.0 for k in CV_KEYS}
        self.gate = {"src": "—", "bpm": 120.0}
        self.next_gate = 0.0
        self.clock = {"src": "—", "bpm": 120.0}
        self.next_clock = 0.0

        self.held, self.max_held, self.latched = set(), set(), set()
        self.touched = False
        self.mouse_button = None
        self.key_timers = {}
        self.touch = None
        self.touch_mode = None
        self.last_touch = (0.0, 0.0)
        self.strike_t = self.gate_t = self.clock_t = -10.0
        self.hover = ""

        self.view = tk.StringVar(value="live")
        self.sel_mode = 0
        self.slow = None
        self.slow_i = 0
        self.slow_stale = False
        self.wscale = self.escale = 1e-9
        self.hist = np.full((N_MODES, HIST), -80.0)
        self.energy = np.zeros(N_MODES)
        self.peak = np.zeros(2)

        self.bindings, self.leds = default_mapping()
        if MAPPING_FILE.exists():
            try:
                data = json.loads(MAPPING_FILE.read_text())
                self.bindings, self.leds = mapping_from_json(data)
                self._pending_mod = data
            except Exception as exc:
                print("Mapping nicht geladen:", exc)

        screen_h = root.winfo_screenheight()
        self.S = max(4.0, min(7.0, (screen_h - 120) / (PANEL_H + 4)))

        main = ttk.Frame(root)
        main.pack(fill="both", expand=True)
        self.build_panel(main)
        self.nb = ttk.Notebook(main)
        self.nb.pack(side="left", fill="both", expand=True, padx=(6, 6), pady=6)
        self.build_analysis()
        self.build_modulation()
        self.build_matrix()
        self.build_mapping()
        self.build_cv()
        self.build_params()

        self.status = ttk.Label(root, anchor="w", padding=(8, 2))
        self.status.pack(fill="x")
        self.hover_label = ttk.Label(root, anchor="w", padding=(8, 0, 8, 4), foreground="#555")
        self.hover_label.pack(fill="x")

        for i in range(1, 5):
            root.bind(f"<KeyPress-{i}>", lambda e, i=i: self.key_down(i, e))
            root.bind(f"<KeyRelease-{i}>", lambda e, i=i: self.key_up(i, e))
        root.bind("<KeyPress-space>", lambda e: self.key_down("space", e))
        root.bind("<KeyRelease-space>", lambda e: self.key_up("space", e))

        self.apply()
        self.running = True
        threading.Thread(target=self.control_loop, daemon=True).start()

    def control_loop(self):
        """Modulation (LFOs, envelopes, CV) at 100 Hz, independent of the screen refresh."""
        while self.running:
            try:
                self.apply()
            except Exception as exc:
                print("Steuerung:", exc)
            time.sleep(0.01)

    # ---------------------------------------------------------------- panel
    def P(self, x, y):
        return (self.pad + x * self.S, self.pad + y * self.S)

    def build_panel(self, parent):
        S, self.pad = self.S, 10
        # the canvas must be a child of `left`: a sibling packed into it would be hidden behind it
        left = ttk.Frame(parent)
        left.pack(side="left", padx=(6, 0), pady=6, anchor="n")
        c = self.panel = tk.Canvas(left, width=PANEL_W * S + 2 * self.pad, height=PANEL_H * S + 2 * self.pad,
                                   bg="#2b2f36", highlightthickness=0)
        c.pack()
        pc = ttk.Frame(left)
        pc.pack(fill="x", pady=(4, 0))
        self.step_btn = ttk.Button(pc, text="Step-Modus (nur PC)", takefocus=0,
                                   command=lambda: self.run_tap("step_mode"))
        self.step_btn.pack(side="left")
        ttk.Label(pc, text="  oder Tasten 1+4", foreground="#888").pack(side="left")
        ttk.Label(pc, text="   Ausgang").pack(side="left")
        self.out_var = tk.DoubleVar(value=to_norm("out_db", 18.0))
        ttk.Scale(pc, from_=0, to=1, variable=self.out_var, length=110, command=lambda _v: self.on_param(
            "out_db", self.out_var)).pack(side="left", padx=3)
        self.out_label = ttk.Label(pc, width=8)
        self.out_label.pack(side="left")
        P = self.P
        c.create_rectangle(*P(0, 0), *P(PANEL_W, PANEL_H), fill="#9c9c9c", outline="#6f6f6f")
        for hx, hy in HOLES:
            x, y = P(hx, hy)
            c.create_oval(x - 1.6 * S, y - 1.6 * S, x + 1.6 * S, y + 1.6 * S, fill="#2b2f36", outline="")
        font = ("Helvetica", -max(9, int(2.6 * S)))

        self.jacks = {}
        for key, label, col, row, kind in JACKS:
            x, y = P(COLS[col], ROWS[row])
            r = JACK_R * S
            ring = c.create_arc(x - r - 5, y - r - 5, x + r + 5, y + r + 5, start=90, extent=1,
                                style="arc", width=3, outline="#ff9a3c", state="hidden")
            c.create_oval(x - r, y - r, x + r, y + r, fill="#262626", outline="#4a4a4a", width=2)
            c.create_oval(x - 0.45 * r, y - 0.45 * r, x + 0.45 * r, y + 0.45 * r, fill="#0e0e0e", outline="#5a5a5a")
            if label:
                c.create_text(*P(COLS[col] - LABEL_DX, ROWS[row]), text=label, font=font,
                              fill="#3a3a3a", justify="center")
            self.jacks[key] = (x, y, r, ring, kind)

        l, t, rr = TOUCH
        self.tx, self.ty = P(l, t)
        self.ts = int((rr - l) * S)
        c.create_rectangle(self.tx - 3, self.ty - 3, self.tx + self.ts + 3, self.ty + self.ts + 3,
                           fill="#2f3431", outline="#4f5a55", width=2)
        self.bg_rgb = (47, 52, 49)
        self.photo = ImageTk.PhotoImage(Image.new("RGB", (self.ts, self.ts), self.bg_rgb))
        c.create_image(self.tx, self.ty, image=self.photo, anchor="nw")
        self.contour_id = c.create_polygon(0, 0, 0, 0, fill="", outline="#e8e8e8", width=2)
        self.contour_src = None
        self.markers = {}
        for k, color, text in (("e", "#ff3b3b", ""), ("l", "#3ddc6a", "L"), ("r", "#3b8bff", "R")):
            o = c.create_oval(0, 0, 0, 0, fill=color, outline="white", width=1.5)
            tx = c.create_text(0, 0, text=text, fill="white", font=("Helvetica", -11, "bold"))
            self.markers[k] = (o, tx)
        self.finger = c.create_oval(0, 0, 0, 0, outline="white", width=2, state="hidden")
        self.view_text = c.create_text(self.tx + 6, self.ty + 6, anchor="nw", fill="#dcdcdc",
                                       font=("Helvetica", -max(10, int(2.2 * S))))

        self.led_ids, self.btn_ids = [], []
        for i, x_mm in enumerate(COLS):
            x, y = P(x_mm, LED_Y)
            r = LED_R * S
            self.led_ids.append(c.create_oval(x - r, y - r, x + r, y + r, fill="#3b0d0d", outline="#222"))
            x, y = P(x_mm, BTN_Y)
            r = BTN_R * S
            cap = c.create_oval(x - r, y - r, x + r, y + r, fill="#262626", outline="#444", width=2)
            c.create_text(x, y, text=str(i + 1), fill="#777", font=("Helvetica", -max(10, int(2.4 * S))))
            self.btn_ids.append((x, y, r, cap))

        c.bind("<ButtonPress-1>", self.on_down)
        c.bind("<B1-Motion>", self.on_drag)
        c.bind("<ButtonRelease-1>", self.on_up)
        for b in ("<ButtonPress-2>", "<ButtonPress-3>"):
            c.bind(b, self.on_right)
        c.bind("<MouseWheel>", self.on_wheel)
        c.bind("<Motion>", self.on_hover)
        c.bind("<Leave>", lambda e: setattr(self, "hover", ""))

    def in_touch(self, x, y):
        return self.tx <= x <= self.tx + self.ts and self.ty <= y <= self.ty + self.ts

    def to_plate(self, x, y):
        px = 2 * (x - self.tx) / self.ts - 1
        py = 1 - 2 * (y - self.ty) / self.ts
        return float(np.clip(px, -1, 1)), float(np.clip(py, -1, 1))

    def to_px(self, x, y):
        return self.tx + (x + 1) / 2 * self.ts, self.ty + (1 - y) / 2 * self.ts

    def jack_at(self, x, y):
        for key, (jx, jy, r, _, kind) in self.jacks.items():
            if (x - jx) ** 2 + (y - jy) ** 2 <= (r + 5) ** 2:
                return key, kind
        return None, None

    def button_at(self, x, y):
        for i, (bx, by, r, _) in enumerate(self.btn_ids):
            if (x - bx) ** 2 + (y - by) ** 2 <= (r + 3) ** 2:
                return i + 1
        return None

    # ---------------------------------------------------------------- input events
    def on_down(self, e):
        if self.in_touch(e.x, e.y):
            self.touch_event("down", e)
            return
        b = self.button_at(e.x, e.y)
        if b:
            if b not in self.latched:
                self.mouse_button = b
                self.press(b)
            return
        key, kind = self.jack_at(e.x, e.y)
        if kind == "gate":
            self.gate_strike()
        elif kind == "clock":
            self.clock_pulse()
        elif kind == "cv":
            self.nb.select(self.cv_tab)
            self.cv_widgets[key][0].focus_set()
        elif kind == "audio_in":
            self.nb.select(self.cv_tab)

    def on_drag(self, e):
        if self.touch_mode:
            self.touch_event("move", e)

    def on_up(self, e):
        if self.touch_mode:
            self.touch_event("up", e)
        if self.mouse_button:
            self.release(self.mouse_button)
            self.mouse_button = None

    def on_right(self, e):
        b = self.button_at(e.x, e.y)
        if b:
            if b in self.latched:
                self.latched.discard(b)
                self.release(b)
            else:
                self.latched.add(b)
                self.press(b)
            return
        if self.in_touch(e.x, e.y):
            self.points["r"] = self.to_plate(e.x, e.y)
            self.apply()
            return
        key, kind = self.jack_at(e.x, e.y)
        if kind == "cv":
            self.cv[key]["src"] = "—"
            self.sync_cv_widgets(key)
            self.apply()

    def on_wheel(self, e):
        key, kind = self.jack_at(e.x, e.y)
        if kind != "cv":
            return
        c = self.cv[key]
        if c["src"] == "—":
            c["src"] = "Fest"
        step = 0.1 if abs(e.delta) < 60 else 0.1 * e.delta / 120
        c["volts"] = float(np.clip(c["volts"] + math.copysign(abs(step), e.delta), -5, 5))
        self.sync_cv_widgets(key)
        self.apply()

    def on_hover(self, e):
        key, kind = self.jack_at(e.x, e.y)
        if kind == "cv":
            v = self.cv_now[key]
            dests = ", ".join(f"{MATRIX_SHORT[d]} {a:+.2f}" for d, a in self.matrix["cv:" + key].items()) or "kein Ziel"
            self.hover = (f"{key.upper()}: {self.cv[key]['src']}, {v:+.2f} V → {dests} (Mod-Matrix) · "
                          f"Mausrad = Spannung, Rechtsklick = abziehen")
        elif key:
            self.hover = JACK_INFO.get(key, "")
        elif self.button_at(e.x, e.y):
            b = self.button_at(e.x, e.y)
            bd = self.bindings.get(frozenset({b}))
            desc = f"Halten + Touch: {describe_touch(bd['touch'])}, Antippen: {TAP_ACTIONS[bd['tap']]}" if bd else "frei"
            self.hover = f"Taster {b} (Taste {b}, Rechtsklick = einrasten) · {desc}"
        elif self.in_touch(e.x, e.y):
            self.hover = ("Touch: Klick = anschlagen, Shift = Pickup L, Option/Alt oder Rechtsklick = Pickup R, "
                          "mit gehaltenem Taster = Belegung")
        else:
            self.hover = ""

    def touch_event(self, phase, e):
        if phase == "up":
            self.touch = None
            self.touch_mode = None
            return
        x, y = self.to_plate(e.x, e.y)
        self.touch = self.last_touch = (x, y)
        if phase == "down":
            if e.state & SHIFT:
                self.touch_mode = ("point", "l")
            elif e.state & (ALT | CTRL):
                self.touch_mode = ("point", "r")
            elif self.held:
                self.touch_mode = ("hold",)
            else:
                self.touch_mode = ("play",)
        mode = self.touch_mode
        if mode[0] == "point":
            self.points[mode[1]] = (x, y)
        elif mode[0] == "play":
            self.points["e"] = (x, y)
            self.apply()
            if phase == "down":
                self.strike()
            return
        elif mode[0] == "hold":
            self.touched = True
            bd = self.bindings.get(frozenset(self.held))
            t = bd and bd.get("touch")
            if t:
                if t["type"] == "param":
                    for axis, val in (("x", x), ("y", y)):
                        if t.get(axis):
                            self.base[t[axis]] = from_norm(t[axis], (val + 1) / 2)
                else:
                    self.points[{"strike_pos": "e", "pickup_l": "l", "pickup_r": "r"}[t["type"]]] = (x, y)
        self.apply()

    def key_down(self, k, e):
        if isinstance(e.widget, (tk.Entry, ttk.Entry, tk.Spinbox)):
            return
        timer = self.key_timers.pop(k, None)
        if timer:
            self.root.after_cancel(timer)
            return  # auto-repeat
        if k == "space":
            self.gate_strike()
        elif k not in self.held:
            self.press(k)

    def key_up(self, k, e):
        def done():
            self.key_timers.pop(k, None)
            if k != "space" and k not in self.latched and self.mouse_button != k:
                self.release(k)
        self.key_timers[k] = self.root.after(60, done)

    def press(self, b):
        if b in self.held:
            return
        self.held.add(b)
        self.max_held.add(b)

    def release(self, b):
        if b not in self.held:
            return
        self.held.discard(b)
        if not self.held:
            if not self.touched:
                keys = frozenset(self.max_held)
                bd = self.bindings.get(keys)
                if self.step_mode and len(keys) == 1 and not (bd and bd.get("tap") == "step_mode"):
                    i = next(iter(keys)) - 1
                    self.eng.seq_steps[i] = not self.eng.seq_steps[i]
                    self.step_vars[i].set(self.eng.seq_steps[i])
                elif bd and bd.get("tap"):
                    self.run_tap(bd["tap"])
            self.max_held = set()
            self.touched = False

    def run_tap(self, cmd):
        if cmd == "strike":
            self.strike()
        elif cmd == "seq_start":
            self.eng.seq_start()
        elif cmd == "seq_stop":
            self.eng.seq_stop()
        elif cmd == "seq_toggle":
            self.eng.seq_stop() if self.eng.seq_running else self.eng.seq_start()
        elif cmd == "step_mode":
            self.step_mode = not self.step_mode
        elif cmd == "env":
            self.env_trigger()
        elif cmd == "view":
            order = list(VIEWS)
            self.set_view(order[(order.index(self.view.get()) + 1) % len(order)])
        elif cmd == "silence":
            self.eng.silence()
        elif cmd == "slowmo":
            self.compute_slowmo()
        elif cmd == "reset":
            self.base = {k: v[4] for k, v in ALL_PARAMS.items()}
            self.points = dict(DEFAULT_POINTS)
            self.apply()

    def strike(self):
        self.eng.strike()
        self.strike_t = time.perf_counter()

    def gate_strike(self):
        self.strike()
        self.gate_t = time.perf_counter()

    def clock_pulse(self):
        self.eng.clock_pulse()
        self.clock_t = time.perf_counter()

    # ---------------------------------------------------------------- model glue
    def cv_volts(self, key, now):
        c = self.cv[key]
        if c["src"] == "Fest":
            return c["volts"]
        if c["src"] == "LFO":
            return c["volts"] * math.sin(2 * math.pi * c["rate"] * now)
        return 0.0

    def env_trigger(self):
        now = time.perf_counter()
        for e in ("env1", "env2"):
            self.env_from[e] = self.mod_val[e]
            self.env_start[e] = now

    def update_modulators(self):
        now = time.perf_counter()
        dt = min(now - self.last_ctrl, 0.1)
        self.last_ctrl = now
        if self.eng.trig_count != self.seen_trig:  # every strike also fires the envelopes
            self.seen_trig = self.eng.trig_count
            self.env_trigger()
        for lfo in ("lfo1", "lfo2"):
            ph = self.lfo_phase[lfo] + self.base[f"{lfo}_rate"] * dt
            if ph >= 1.0:
                self.lfo_sh[lfo] = float(np.random.uniform(-1, 1))
            ph %= 1.0
            self.lfo_phase[lfo] = ph
            wave = self.mod[lfo]["wave"]
            if wave == "Sinus":
                v = math.sin(2 * math.pi * ph)
            elif wave == "Dreieck":
                v = 1 - 4 * abs(ph - 0.5)
            elif wave == "Rechteck":
                v = 1.0 if ph < 0.5 else -1.0
            else:
                v = self.lfo_sh[lfo]
            self.mod_val[lfo] = v
        for env in ("env1", "env2"):
            t0 = self.env_start[env]
            if t0 is None:
                self.mod_val[env] = 0.0
                continue
            t = (now - t0) * 1000.0
            att, dec = self.base[f"{env}_attack"], self.base[f"{env}_decay"]
            if t < att:
                v = self.env_from[env] + (1.0 - self.env_from[env]) * t / att
            else:
                v = math.exp(-5.0 * (t - att) / dec)
                if v < 1e-3:
                    v = 0.0
                    self.env_start[env] = None
            self.mod_val[env] = v

    def apply(self):
        with self.lock:
            now = time.perf_counter() - self.t0
            self.update_modulators()
            # source values: CV -1..1 (+-5 V), LFO -1..1 and envelope 0..1 times their level
            for key in CV_KEYS:
                v = self.cv_volts(key, now)
                self.cv_now[key] = v
                self.src_now["cv:" + key] = v / 5
            for src in ("lfo1", "lfo2"):
                self.src_now[src] = self.mod_val[src] * self.base[f"{src}_depth"]
            for src in ("env1", "env2"):
                self.src_now[src] = self.mod_val[src] * self.base[f"{src}_amount"]
            offset = {}
            for src, row in self.matrix.items():
                val = self.src_now[src]
                if val:
                    scale = MOD_SCALE.get(src, 0.5)
                    for dest, amount in row.items():
                        if amount:
                            offset[dest] = offset.get(dest, 0.0) + scale * amount * val
            eff = dict(self.base)
            for key, off in offset.items():
                if off:
                    eff[key] = from_norm(key, to_norm(key, self.base[key]) + off)
            self.eng.seq_bpm = self.base["bpm"]
            self.eng.out_db = self.base["out_db"]
            if self.eng.update(eff, self.points) and self.slow is not None:
                self.slow_stale = True

    def set_view(self, v):
        self.view.set(v)
        if v == "slowmo" and self.slow is None:
            self.compute_slowmo()

    def compute_slowmo(self):
        self.status.config(text="Zeitlupe wird berechnet …")
        self.root.update_idletasks()
        self.slow = self.eng.slow_motion()
        self.slow_i = 0
        self.slow_stale = False
        self.view.set("slowmo")

    # ---------------------------------------------------------------- right side
    def build_analysis(self):
        tab = ttk.Frame(self.nb, padding=4)
        self.nb.add(tab, text="Analyse")
        self.analysis_tab = tab
        bar = ttk.Frame(tab)
        bar.pack(fill="x")
        ttk.Label(bar, text="Touchfeld zeigt:").pack(side="left")
        for k, label in VIEWS.items():
            ttk.Radiobutton(bar, text=label, value=k, variable=self.view, takefocus=0,
                            command=lambda k=k: self.set_view(k)).pack(side="left", padx=3)
        ttk.Button(bar, text="Zeitlupe neu", takefocus=0, command=self.compute_slowmo).pack(side="right")

        fig = self.fig = Figure(figsize=(6.4, 7.0), dpi=100)
        gs = fig.add_gridspec(3, 1, height_ratios=[1, 1, 0.7], hspace=0.6,
                              left=0.12, right=0.97, top=0.95, bottom=0.08)
        am = self.ax_modes = fig.add_subplot(gs[0])
        am.set_xscale("log")
        am.set_ylim(-70, 25)
        am.set_title("Modenenergie (Klick wählt Mode für »Einzelmode«)", fontsize=9)
        am.set_xlabel("Frequenz (Hz)", fontsize=8)
        am.set_ylabel("dB", fontsize=8)
        self.mode_lines = LineCollection([], linewidths=1.6)
        am.add_collection(self.mode_lines)
        self.tau_line = am.axhline(0, color="#d9534f", lw=1, ls="--")
        self.tau_text = am.text(0.99, 0.95, "", transform=am.transAxes, ha="right", va="top",
                                fontsize=8, color="#d9534f")
        self.sel_marker, = am.plot([], [], "v", color="black", ms=7)

        aw = self.ax_fall = fig.add_subplot(gs[1])
        self.fall_img = aw.imshow(self.hist, aspect="auto", origin="lower", cmap="magma",
                                  vmin=-70, vmax=10, interpolation="nearest",
                                  extent=(-HIST * TICK_MS / 1000, 0, 0.5, N_MODES + 0.5))
        aw.set_title("Energieverlauf: Mode über Zeit (Energiewanderung = Nichtlinearität)", fontsize=9)
        aw.set_xlabel("Zeit (s)", fontsize=8)
        aw.set_ylabel("Mode", fontsize=8)

        asc = self.ax_scope = fig.add_subplot(gs[2])
        t = np.arange(SCOPE_LEN) / FS * 1000
        self.scope_l, = asc.plot(t, np.zeros(SCOPE_LEN), color="#2ca05a", lw=0.8, label="L")
        self.scope_r, = asc.plot(t, np.zeros(SCOPE_LEN), color="#2f6fd6", lw=0.8, label="R")
        asc.set_ylim(-1, 1)
        asc.set_xlim(0, t[-1])
        asc.set_title("Ausgang", fontsize=9)
        asc.set_xlabel("ms", fontsize=8)
        asc.legend(loc="upper right", fontsize=7)
        for ax in (am, aw, asc):
            ax.tick_params(labelsize=7)

        self.animated = [self.mode_lines, self.tau_line, self.tau_text, self.sel_marker,
                         self.fall_img, self.scope_l, self.scope_r]
        for a in self.animated:
            a.set_animated(True)
        self.mpl_bg = None
        self.mpl = FigureCanvasTkAgg(fig, master=tab)
        self.mpl.get_tk_widget().pack(fill="both", expand=True)
        self.mpl.mpl_connect("button_press_event", self.on_mode_click)
        self.mpl.mpl_connect("draw_event", lambda e: setattr(self, "mpl_bg", None))

    def on_mode_click(self, ev):
        if ev.inaxes is not self.ax_modes or ev.xdata is None:
            return
        freqs = self.eng.runtime[0]
        self.sel_mode = int(np.argmin(np.abs(np.log(freqs) - math.log(max(ev.xdata, 1e-3)))))
        self.set_view("mode")

    def load_modulation(self, data):
        matrix = default_matrix()
        if isinstance(data.get("matrix"), dict):
            matrix = {src: {} for src in MOD_SOURCES}
            for src, row in data["matrix"].items():
                if src in matrix and isinstance(row, dict):
                    matrix[src] = {d: float(a) for d, a in row.items() if d in PARAMS and a}
        for src, cfg in (data.get("modulation") or {}).items():
            if src in self.mod and cfg.get("wave") in LFO_WAVES:
                self.mod[src]["wave"] = cfg["wave"]
            if src in matrix and cfg.get("dest") in PARAMS and "matrix" not in data:  # older files
                matrix[src][cfg["dest"]] = 1.0
        self.matrix = matrix
        if hasattr(self, "matrix_canvas"):
            self.draw_matrix()
        steps = data.get("seq_steps")
        if isinstance(steps, list) and len(steps) == SEQ_STEPS:
            self.eng.seq_steps[:] = [bool(x) for x in steps]
        if hasattr(self, "mod_widgets"):
            for src, (wave_cb, _) in self.mod_widgets.items():
                if wave_cb is not None:
                    wave_cb.set(self.mod[src]["wave"])
            for i, v in enumerate(self.step_vars):
                v.set(self.eng.seq_steps[i])

    def build_modulation(self):
        tab = ttk.Frame(self.nb, padding=8)
        self.nb.add(tab, text="Sequencer & Modulation")

        sq = ttk.LabelFrame(tab, text="Sequencer (4 Schritte, jeder Schritt löst Anschlag + Envelopes aus)",
                            padding=6)
        sq.pack(fill="x")
        row = ttk.Frame(sq)
        row.grid(row=0, column=0, columnspan=3, sticky="w")
        ttk.Button(row, text="▶ Start (Taster 1)", takefocus=0, command=self.eng.seq_start).pack(side="left")
        ttk.Button(row, text="■ Stopp (Taster 4)", takefocus=0, command=self.eng.seq_stop).pack(side="left", padx=4)
        ttk.Label(row, text="  Schritte:").pack(side="left")
        self.step_vars = []
        for i in range(SEQ_STEPS):
            v = tk.BooleanVar(value=self.eng.seq_steps[i])
            ttk.Checkbutton(row, text=str(i + 1), variable=v, takefocus=0,
                            command=lambda i=i, v=v: self.eng.seq_steps.__setitem__(i, v.get())
                            ).pack(side="left")
            self.step_vars.append(v)
        self.seq_label = ttk.Label(row, width=26)
        self.seq_label.pack(side="left", padx=8)
        self.param_slider(sq, 1, "bpm", 260)
        ttk.Label(sq, foreground="#666", text=(
            "Taster 1+4 gleichzeitig: Step-Modus, dann schaltet jeder Taster seinen Schritt; "
            "1+4 noch einmal beendet ihn.")).grid(row=2, column=0, columnspan=3, sticky="w")

        self.mod_widgets = {}
        for src, title in (("lfo1", "LFO 1"), ("lfo2", "LFO 2"), ("env1", "Envelope 1 (AD)"),
                           ("env2", "Envelope 2 (AD)")):
            lf = ttk.LabelFrame(tab, text=title, padding=6)
            lf.pack(fill="x", pady=(6, 0))
            top = ttk.Frame(lf)
            top.grid(row=0, column=0, columnspan=3, sticky="w")
            wave_cb = None
            if src.startswith("lfo"):
                ttk.Label(top, text="Form").pack(side="left")
                wave_cb = ttk.Combobox(top, values=LFO_WAVES, state="readonly", width=13)
                wave_cb.set(self.mod[src]["wave"])
                wave_cb.bind("<<ComboboxSelected>>",
                             lambda e, src=src, cb=wave_cb: self.mod[src].update(wave=cb.get()))
                wave_cb.pack(side="left", padx=(2, 10))
            ttk.Label(top, text="Ziele: Reiter »Mod-Matrix«", foreground="#888").pack(side="left", padx=4)
            if src.startswith("env"):
                ttk.Button(top, text="Auslösen", takefocus=0, command=self.env_trigger).pack(side="left", padx=8)
            bar = ttk.Progressbar(top, length=120, maximum=1.0)
            bar.pack(side="left", padx=8)
            keys = ([f"{src}_rate", f"{src}_depth"] if src.startswith("lfo")
                    else [f"{src}_attack", f"{src}_decay", f"{src}_amount"])
            for r, key in enumerate(keys, start=1):
                self.param_slider(lf, r, key, 240)
            self.mod_widgets[src] = (wave_cb, bar)
        ttk.Label(tab, foreground="#666", wraplength=600, justify="left", text=(
            "Tiefe/Menge skaliert die Quelle für alle ihre Ziele in der Mod-Matrix. "
            "Envelopes starten bei jedem Anschlag (Touch, GATE, Sequencer, Taster).")
        ).pack(anchor="w", pady=6)
        if getattr(self, "_pending_mod", None):
            self.load_modulation(self._pending_mod)

    def build_matrix(self):
        tab = ttk.Frame(self.nb, padding=8)
        self.nb.add(tab, text="Mod-Matrix")
        ttk.Label(tab, wraplength=640, justify="left", text=(
            "Zeilen = Quellen, Spalten = Ziele. Mausrad oder Ziehen (hoch/runter) ändert die Menge, "
            "Doppelklick oder Rechtsklick setzt sie auf 0. Menge ±1: CV (±5 V) und LFO verschieben das "
            "Ziel um ± die halbe Reglerbreite, Envelopes um die ganze. Der Balken links zeigt die Quelle live.")
        ).pack(anchor="w", pady=(0, 6))
        self.mx_cols = list(PARAMS)
        self.mx_rows = list(MOD_SOURCES)
        self.mx_cw, self.mx_ch, self.mx_lw, self.mx_hh = 46, 28, 130, 26
        w = self.mx_lw + self.mx_cw * len(self.mx_cols) + 4
        h = self.mx_hh + self.mx_ch * len(self.mx_rows) + 4
        c = self.matrix_canvas = tk.Canvas(tab, width=w, height=h, bg="#2b2f36", highlightthickness=0)
        c.pack(anchor="w")
        for j, d in enumerate(self.mx_cols):
            c.create_text(self.mx_lw + self.mx_cw * (j + 0.5), self.mx_hh / 2, text=MATRIX_SHORT[d],
                          fill="#dcdcdc", font=("Helvetica", -12))
        self.mx_cells, self.mx_bars = {}, {}
        for i, src in enumerate(self.mx_rows):
            y0 = self.mx_hh + self.mx_ch * i
            c.create_text(self.mx_lw - 8, y0 + self.mx_ch / 2, text=MOD_SOURCES[src], anchor="e",
                          fill="#dcdcdc", font=("Helvetica", -12))
            c.create_rectangle(4, y0 + 10, 34, y0 + 18, outline="#555")
            self.mx_bars[src] = c.create_rectangle(19, y0 + 11, 19, y0 + 17, outline="", fill="#7bd88f")
            for j, d in enumerate(self.mx_cols):
                x0 = self.mx_lw + self.mx_cw * j
                r = c.create_rectangle(x0 + 1, y0 + 1, x0 + self.mx_cw - 1, y0 + self.mx_ch - 1,
                                       outline="#3e444d", fill="#22262c")
                t = c.create_text(x0 + self.mx_cw / 2, y0 + self.mx_ch / 2, text="", fill="white",
                                  font=("Helvetica", -11))
                self.mx_cells[(src, d)] = (r, t)
        self.mx_drag = None
        c.bind("<MouseWheel>", self.on_matrix_wheel)
        c.bind("<ButtonPress-1>", self.on_matrix_press)
        c.bind("<B1-Motion>", self.on_matrix_drag)
        c.bind("<ButtonRelease-1>", lambda e: setattr(self, "mx_drag", None))
        c.bind("<Double-Button-1>", lambda e: self.set_matrix(self.matrix_cell(e), 0.0))
        for b in ("<ButtonPress-2>", "<ButtonPress-3>"):
            c.bind(b, lambda e: self.set_matrix(self.matrix_cell(e), 0.0))
        row = ttk.Frame(tab)
        row.pack(anchor="w", pady=6)
        ttk.Button(row, text="Standard (jede Buchse auf ihren Parameter)", takefocus=0,
                   command=lambda: (setattr(self, "matrix", default_matrix()), self.draw_matrix())).pack(side="left")
        ttk.Button(row, text="Alles auf 0", takefocus=0,
                   command=lambda: (setattr(self, "matrix", {s: {} for s in MOD_SOURCES}), self.draw_matrix())
                   ).pack(side="left", padx=6)
        self.draw_matrix()

    def matrix_cell(self, e):
        j = int((e.x - self.mx_lw) // self.mx_cw)
        i = int((e.y - self.mx_hh) // self.mx_ch)
        if e.x < self.mx_lw or e.y < self.mx_hh or not (0 <= i < len(self.mx_rows) and 0 <= j < len(self.mx_cols)):
            return None
        return self.mx_rows[i], self.mx_cols[j]

    def set_matrix(self, cell, value):
        if cell is None:
            return
        src, d = cell
        value = round(float(np.clip(value, -1.0, 1.0)), 2)
        if value:
            self.matrix[src][d] = value
        else:
            self.matrix[src].pop(d, None)
        self.draw_matrix(cell)

    def on_matrix_wheel(self, e):
        cell = self.matrix_cell(e)
        if cell:
            step = 0.05 if abs(e.delta) < 60 else 0.05 * abs(e.delta) / 120
            self.set_matrix(cell, self.matrix[cell[0]].get(cell[1], 0.0) + math.copysign(step, e.delta))

    def on_matrix_press(self, e):
        cell = self.matrix_cell(e)
        self.mx_drag = (cell, e.y, self.matrix[cell[0]].get(cell[1], 0.0)) if cell else None

    def on_matrix_drag(self, e):
        if self.mx_drag:
            cell, y0, v0 = self.mx_drag
            self.set_matrix(cell, v0 + (y0 - e.y) / 100.0)

    def draw_matrix(self, only=None):
        for (src, d), (r, t) in self.mx_cells.items():
            if only and (src, d) != only:
                continue
            v = self.matrix[src].get(d, 0.0)
            if v:
                a = 0.25 + 0.75 * abs(v)
                base = np.array([255, 154, 60]) if v > 0 else np.array([56, 182, 255])
                rgb = (np.array([34, 38, 44]) * (1 - a) + base * a).astype(int)
                self.matrix_canvas.itemconfig(r, fill="#%02x%02x%02x" % tuple(rgb))
                self.matrix_canvas.itemconfig(t, text=f"{v:+.2f}")
            else:
                self.matrix_canvas.itemconfig(r, fill="#22262c")
                self.matrix_canvas.itemconfig(t, text="")

    def update_modulation_view(self):
        for i, src in enumerate(self.mx_rows):
            v = float(np.clip(self.src_now[src], -1, 1))
            y0 = self.mx_hh + self.mx_ch * i
            self.matrix_canvas.coords(self.mx_bars[src], 19, y0 + 11, 19 + 15 * v, y0 + 17)
        for src, (_, bar) in self.mod_widgets.items():
            v = self.mod_val[src]
            bar["value"] = (v + 1) / 2 if src.startswith("lfo") else v
        eng = self.eng
        cur = eng.seq_current + 1 if eng.seq_running else "–"
        self.seq_label.config(text=f"{'läuft' if eng.seq_running else 'steht'}, Schritt {cur}"
                                   f"{'  · externe Clock' if eng.seq_ext else ''}"
                                   f"{'  · STEP-MODUS' if self.step_mode else ''}")
        for i, v in enumerate(self.step_vars):
            if v.get() != eng.seq_steps[i]:
                v.set(eng.seq_steps[i])

    def build_mapping(self):
        tab = ttk.Frame(self.nb, padding=8)
        self.nb.add(tab, text="Taster & LEDs")
        ttk.Label(tab, wraplength=600, justify="left", text=(
            "Halten + Touch: Taster (oder Kombination) halten und auf der Platte wischen.  "
            "Antippen: drücken und loslassen, ohne die Platte zu berühren.  "
            "Taster: Tasten 1–4 oder Maus, Rechtsklick rastet einen Taster ein (für Kombinationen mit der Maus).")
        ).pack(fill="x", pady=(0, 6))

        self.tree = ttk.Treeview(tab, columns=("keys", "touch", "tap"), show="headings", height=9)
        for col, text, w in (("keys", "Taster", 90), ("touch", "Halten + Touch", 330), ("tap", "Antippen", 160)):
            self.tree.heading(col, text=text)
            self.tree.column(col, width=w, anchor="w")
        self.tree.pack(fill="x")
        self.tree.bind("<<TreeviewSelect>>", self.on_tree_select)

        ed = ttk.LabelFrame(tab, text="Belegung bearbeiten", padding=6)
        ed.pack(fill="x", pady=8)
        row = ttk.Frame(ed)
        row.pack(fill="x")
        ttk.Label(row, text="Taster:").pack(side="left")
        self.ed_keys = [tk.BooleanVar() for _ in range(4)]
        for i, v in enumerate(self.ed_keys):
            ttk.Checkbutton(row, text=str(i + 1), variable=v, takefocus=0).pack(side="left", padx=2)

        grid = ttk.Frame(ed)
        grid.pack(fill="x", pady=4)
        param_labels = ["—"] + [ALL_PARAMS[k][0] for k in ALL_PARAMS]
        self.param_by_label = {ALL_PARAMS[k][0]: k for k in ALL_PARAMS}
        self.ed_touch = ttk.Combobox(grid, values=list(TOUCH_TYPES.values()), state="readonly", width=16)
        self.ed_x = ttk.Combobox(grid, values=param_labels, state="readonly", width=20)
        self.ed_y = ttk.Combobox(grid, values=param_labels, state="readonly", width=20)
        self.ed_tap = ttk.Combobox(grid, values=list(TAP_ACTIONS.values()), state="readonly", width=22)
        for c, (label, w) in enumerate((("Halten + Touch", self.ed_touch), ("X-Achse", self.ed_x),
                                        ("Y-Achse", self.ed_y), ("Antippen", self.ed_tap))):
            ttk.Label(grid, text=label).grid(row=0, column=c, sticky="w", padx=3)
            w.grid(row=1, column=c, sticky="w", padx=3)
        for w in (self.ed_touch, self.ed_x, self.ed_y, self.ed_tap):
            w.set("—")

        btns = ttk.Frame(ed)
        btns.pack(fill="x")
        for text, cmd in (("Übernehmen", self.editor_apply), ("Löschen", self.editor_delete),
                          ("Standard", self.mapping_default), ("Speichern", self.mapping_save),
                          ("Laden", self.mapping_load)):
            ttk.Button(btns, text=text, command=cmd, takefocus=0).pack(side="left", padx=2)

        lf = ttk.LabelFrame(tab, text="LEDs", padding=6)
        lf.pack(fill="x")
        self.led_boxes = []
        for i in range(4):
            ttk.Label(lf, text=f"LED {i + 1}").grid(row=0, column=i, sticky="w", padx=4)
            cb = ttk.Combobox(lf, values=list(LED_MODES.values()), state="readonly", width=22)
            cb.grid(row=1, column=i, padx=4)
            cb.bind("<<ComboboxSelected>>", lambda e, i=i: self.on_led_change(i))
            self.led_boxes.append(cb)
        ttk.Label(tab, foreground="#666", text=f"Speichern schreibt {MAPPING_FILE.name} (wird beim Start geladen)."
                  ).pack(anchor="w", pady=4)
        self.refresh_mapping()

    def refresh_mapping(self):
        self.tree.delete(*self.tree.get_children())
        for keys, bd in sorted(self.bindings.items(), key=lambda kv: (len(kv[0]), sorted(kv[0]))):
            iid = "+".join(str(k) for k in sorted(keys))
            self.tree.insert("", "end", iid=iid, values=(iid, describe_touch(bd["touch"]), TAP_ACTIONS[bd["tap"]]))
        for i, cb in enumerate(self.led_boxes):
            cb.set(LED_MODES[self.leds[i]])

    def on_tree_select(self, e):
        sel = self.tree.selection()
        if not sel:
            return
        keys = frozenset(int(k) for k in sel[0].split("+"))
        bd = self.bindings[keys]
        for i, v in enumerate(self.ed_keys):
            v.set(i + 1 in keys)
        t = bd["touch"] or {}
        self.ed_touch.set(TOUCH_TYPES[t.get("type", "")])
        self.ed_x.set(ALL_PARAMS[t["x"]][0] if t.get("x") else "—")
        self.ed_y.set(ALL_PARAMS[t["y"]][0] if t.get("y") else "—")
        self.ed_tap.set(TAP_ACTIONS[bd["tap"]])

    def editor_apply(self):
        keys = frozenset(i + 1 for i, v in enumerate(self.ed_keys) if v.get())
        if not keys:
            messagebox.showinfo("Belegung", "Bitte mindestens einen Taster wählen.")
            return
        typ = {v: k for k, v in TOUCH_TYPES.items()}[self.ed_touch.get()]
        touch = None
        if typ == "param":
            x, y = self.param_by_label.get(self.ed_x.get()), self.param_by_label.get(self.ed_y.get())
            if x or y:
                touch = {"type": "param", "x": x, "y": y}
        elif typ:
            touch = {"type": typ}
        tap = {v: k for k, v in TAP_ACTIONS.items()}[self.ed_tap.get()]
        if touch or tap:
            self.bindings[keys] = {"touch": touch, "tap": tap}
        else:
            self.bindings.pop(keys, None)
        self.refresh_mapping()

    def editor_delete(self):
        for iid in self.tree.selection():
            self.bindings.pop(frozenset(int(k) for k in iid.split("+")), None)
        self.refresh_mapping()

    def mapping_default(self):
        self.bindings, self.leds = default_mapping()
        self.refresh_mapping()

    def mapping_save(self):
        data = mapping_to_json(self.bindings, self.leds)
        data["modulation"] = self.mod
        data["matrix"] = {src: {d: a for d, a in row.items() if a} for src, row in self.matrix.items()}
        data["seq_steps"] = list(self.eng.seq_steps)
        MAPPING_FILE.write_text(json.dumps(data, indent=2, ensure_ascii=False))
        self.hover = f"Gespeichert: {MAPPING_FILE}"

    def mapping_load(self):
        if not MAPPING_FILE.exists():
            messagebox.showinfo("Belegung", f"{MAPPING_FILE.name} gibt es noch nicht.")
            return
        data = json.loads(MAPPING_FILE.read_text())
        self.bindings, self.leds = mapping_from_json(data)
        self.load_modulation(data)
        self.refresh_mapping()

    def on_led_change(self, i):
        self.leds[i] = {v: k for k, v in LED_MODES.items()}[self.led_boxes[i].get()]

    def build_cv(self):
        tab = self.cv_tab = ttk.Frame(self.nb, padding=8)
        self.nb.add(tab, text="CV & Gate")
        ttk.Label(tab, wraplength=600, justify="left", text=(
            "Virtuelle Patchkabel. Wohin eine Buchse wirkt, steht im Reiter »Mod-Matrix« "
            "(Standard: auf den Parameter ihrer Beschriftung, ±5 V = ± halbe Reglerbreite). LFO: Spannung = Tiefe.")).grid(row=0, column=0, columnspan=6, sticky="w")
        for c, h in enumerate(("Buchse", "Quelle", "Spannung / Tiefe", "", "LFO-Rate", "")):
            ttk.Label(tab, text=h, foreground="#555").grid(row=1, column=c, sticky="w", padx=3, pady=(8, 2))
        self.cv_widgets = {}
        label_of = {j[0]: j[1].replace("\n", " ") for j in JACKS}
        for r, key in enumerate(CV_KEYS, start=2):
            ttk.Label(tab, text=label_of[key]).grid(row=r, column=0, sticky="w", padx=3)
            src = ttk.Combobox(tab, values=["—", "Fest", "LFO"], state="readonly", width=6)
            src.set("—")
            volts = tk.DoubleVar(value=0.0)
            vs = ttk.Scale(tab, from_=-5, to=5, variable=volts, length=170)
            vl = ttk.Label(tab, width=8)
            rate = tk.DoubleVar(value=to_lograte(0.5))
            rs = ttk.Scale(tab, from_=0, to=1, variable=rate, length=120)
            rl = ttk.Label(tab, width=8)
            for c, w in enumerate((src, vs, vl, rs, rl), start=1):
                w.grid(row=r, column=c, sticky="w", padx=3, pady=2)

            def changed(*_, key=key, src=src, volts=volts, rate=rate):
                c = self.cv[key]
                c["src"], c["volts"], c["rate"] = src.get(), volts.get(), from_lograte(rate.get())
                self.sync_cv_widgets(key, labels_only=True)
                self.apply()
            src.bind("<<ComboboxSelected>>", changed)
            vs.config(command=changed)
            rs.config(command=changed)
            self.cv_widgets[key] = (src, volts, vl, rate, rl)
            self.sync_cv_widgets(key)

        r = len(CV_KEYS) + 2
        ttk.Separator(tab).grid(row=r, column=0, columnspan=6, sticky="ew", pady=8)
        ttk.Label(tab, text="TRIG  →  Anschlag").grid(row=r + 1, column=0, sticky="w", padx=3)
        self.gate_src = ttk.Combobox(tab, values=["—", "Takt"], state="readonly", width=6)
        self.gate_src.set("—")
        self.gate_bpm = tk.DoubleVar(value=120)
        self.gate_label = ttk.Label(tab, text="120 BPM", width=8)

        def gate_changed(*_):
            self.gate["src"], self.gate["bpm"] = self.gate_src.get(), self.gate_bpm.get()
            self.gate_label.config(text=f"{self.gate['bpm']:.0f} BPM")
            self.next_gate = 0.0
        self.gate_src.bind("<<ComboboxSelected>>", gate_changed)
        self.gate_src.grid(row=r + 1, column=1, sticky="w", padx=3)
        ttk.Scale(tab, from_=20, to=300, variable=self.gate_bpm, length=170,
                  command=gate_changed).grid(row=r + 1, column=2, sticky="w", padx=3)
        self.gate_label.grid(row=r + 1, column=3, sticky="w")
        ttk.Label(tab, text="(oder Leertaste / Klick auf TRIG)", foreground="#666").grid(
            row=r + 1, column=4, columnspan=2, sticky="w")

        ttk.Label(tab, text="CLOCK  →  Sequencer").grid(row=r + 2, column=0, sticky="w", padx=3)
        self.clock_src = ttk.Combobox(tab, values=["—", "Takt"], state="readonly", width=6)
        self.clock_src.set("—")
        self.clock_bpm = tk.DoubleVar(value=120)
        self.clock_label = ttk.Label(tab, text="120 BPM", width=8)

        def clock_changed(*_):
            self.clock["src"], self.clock["bpm"] = self.clock_src.get(), self.clock_bpm.get()
            self.clock_label.config(text=f"{self.clock['bpm']:.0f} BPM")
            self.next_clock = 0.0
        self.clock_src.bind("<<ComboboxSelected>>", clock_changed)
        self.clock_src.grid(row=r + 2, column=1, sticky="w", padx=3)
        ttk.Scale(tab, from_=20, to=300, variable=self.clock_bpm, length=170,
                  command=clock_changed).grid(row=r + 2, column=2, sticky="w", padx=3)
        self.clock_label.grid(row=r + 2, column=3, sticky="w")
        ttk.Label(tab, text="(1 Puls = 1 Schritt, Klick auf CLOCK)", foreground="#666").grid(
            row=r + 2, column=4, columnspan=2, sticky="w")

        ttk.Label(tab, text="EXC IN  →  Anregung").grid(row=r + 3, column=0, sticky="w", padx=3)
        self.exc_src = ttk.Combobox(tab, values=["—", "Mikrofon / Line-In"], state="readonly", width=16)
        self.exc_src.set("—")
        self.exc_gain = tk.DoubleVar(value=to_loggain(self.eng.exc_gain))
        self.exc_label = ttk.Label(tab, width=8, text=f"×{self.eng.exc_gain:.3g}")

        def exc_src_changed(*_):
            try:
                self.eng.set_input(self.exc_src.get() != "—")
            except Exception as exc:
                self.exc_src.set("—")
                messagebox.showwarning("EXC IN", f"Audioeingang nicht verfügbar:\n{exc}")

        def exc_gain_changed(*_):
            self.eng.exc_gain = from_loggain(self.exc_gain.get())
            self.exc_label.config(text=f"×{self.eng.exc_gain:.3g}")
        self.exc_src.bind("<<ComboboxSelected>>", exc_src_changed)
        self.exc_src.grid(row=r + 3, column=1, sticky="w", padx=3)
        ttk.Scale(tab, from_=0, to=1, variable=self.exc_gain, length=170,
                  command=exc_gain_changed).grid(row=r + 3, column=2, sticky="w", padx=3)
        self.exc_label.grid(row=r + 3, column=3, sticky="w")
        ttk.Label(tab, text="Achtung Rückkopplung mit Lautsprechern", foreground="#666").grid(
            row=r + 3, column=4, columnspan=2, sticky="w")

    def sync_cv_widgets(self, key, labels_only=False):
        src, volts, vl, rate, rl = self.cv_widgets[key]
        c = self.cv[key]
        if not labels_only:
            src.set(c["src"])
            volts.set(c["volts"])
            rate.set(to_lograte(c["rate"]))
        vl.config(text=f"{c['volts']:+.2f} V")
        rl.config(text=f"{c['rate']:.2f} Hz")

    def build_params(self):
        tab = ttk.Frame(self.nb, padding=8)
        self.nb.add(tab, text="Parameter")
        ttk.Label(tab, wraplength=600, justify="left", text=(
            "Grundwerte (entsprechen den Werten, die die Taster per Touch setzen). "
            "Rechts nach dem Pfeil: Wert inklusive CV, LFO und Envelope.")).grid(row=0, column=0, columnspan=3, sticky="w", pady=(0, 6))
        for r, key in enumerate(PARAMS, start=1):
            self.param_slider(tab, r, key, 280)
        ttk.Button(tab, text="Alles zurücksetzen", takefocus=0,
                   command=lambda: self.run_tap("reset")).grid(row=len(PARAMS) + 1, column=1, sticky="w", pady=8)

    def param_slider(self, parent, row, key, length=240):
        ttk.Label(parent, text=ALL_PARAMS[key][0]).grid(row=row, column=0, sticky="w", padx=3)
        var = tk.DoubleVar(value=to_norm(key, self.base[key]))
        drag = {"on": False}
        s = ttk.Scale(parent, from_=0, to=1, variable=var, length=length,
                      command=lambda _v: self.on_param(key, var))
        s.grid(row=row, column=1, padx=3, pady=1, sticky="w")
        s.bind("<ButtonPress-1>", lambda e: drag.update(on=True))
        s.bind("<ButtonRelease-1>", lambda e: drag.update(on=False))
        lab = ttk.Label(parent, width=18)
        lab.grid(row=row, column=2, sticky="w")
        self.sliders.append((key, var, lab, drag))

    def on_param(self, key, var):
        self.base[key] = from_norm(key, var.get())
        self.apply()

    # ---------------------------------------------------------------- refresh
    def tick(self):
        t = time.perf_counter()
        try:
            self.step()
        except Exception as exc:  # keep the GUI alive, show the problem
            self.status.config(text=f"Fehler: {exc!r}")
            raise
        finally:
            spent = (time.perf_counter() - t) * 1000
            self.root.after(max(5, int(TICK_MS - spent)), self.tick)

    def step(self):
        now = time.perf_counter()
        rel = now - self.t0
        if self.gate["src"] == "Takt":
            if self.next_gate <= 0 or rel >= self.next_gate + 1.0:
                self.next_gate = rel
            if rel >= self.next_gate:
                self.gate_strike()
                self.next_gate += 60.0 / max(self.gate["bpm"], 1.0)
        if self.clock["src"] == "Takt":
            if self.next_clock <= 0 or rel >= self.next_clock + 1.0:
                self.next_clock = rel
            if rel >= self.next_clock:
                self.clock_pulse()
                self.next_clock += 60.0 / max(self.clock["bpm"], 1.0)

        eng = self.eng
        rt = eng.runtime
        n = len(rt[1])
        z = eng.states[:n].copy()
        self.energy = 0.5 * np.abs(z) ** 2
        db = 10 * np.log10(self.energy + 1e-12)
        self.hist[:, :-1] = self.hist[:, 1:]
        self.hist[:, -1] = -80.0
        self.hist[:n, -1] = db
        self.peak = eng.peak.copy()
        eng.peak[:] = 0.0
        g = eng.lim_gain
        eng.lim_gain = 1.0
        self.lim_db = min(0.0, 20 * math.log10(max(g, 1e-6)))

        self.render_plate(z, n, rt[0])
        self.update_panel(now)
        if self.nb.select() == str(self.analysis_tab):
            self.update_analysis(db, n, rt[0])
        self.sync_params()
        freqs = rt[0]
        over = int((self.energy > eng.p["tau"]).sum())
        self.status.config(text=(
            f"Audio-Last {eng.load * 100:3.0f} %   Peak L {self.peak[0]:.2f} R {self.peak[1]:.2f}   "
            f"Limiter {self.lim_db:5.1f} dB   Modi über τ: {over}   {n} Modi, "
            f"{freqs[0]:.1f} Hz … {freqs[-1]:.0f} Hz   "
            f"Taster: {'+'.join(str(b) for b in sorted(self.held)) or '–'}   "
            f"Seq: {'läuft' if eng.seq_running else 'steht'}"
            f"{' (Clock)' if eng.seq_ext else ''}"
            f"{' · STEP-MODUS' if self.step_mode else ''}"))
        self.update_modulation_view()
        self.step_btn.config(text="Step-Modus beenden" if self.step_mode else "Step-Modus (nur PC)")
        self.out_label.config(text=f"{self.base['out_db']:+.0f} dB")
        if abs(self.out_var.get() - to_norm("out_db", self.base["out_db"])) > 1e-6:
            self.out_var.set(to_norm("out_db", self.base["out_db"]))
        self.hover_label.config(text=self.hover)

    def render_plate(self, z, n, freqs):
        eng = self.eng
        view = self.view.get()
        diverging = True
        mask, phi, phi2, contour = eng.geo
        if view == "slowmo" and self.slow is not None:
            field, scales, dt, mask = self.slow
            i = self.slow_i % len(field)
            self.slow_i += 1
            vals = field[i] / scales[i]
            text = f"Zeitlupe  t = {i * dt * 1e3:5.2f} ms  (1:{TICK_MS / 1000 / dt:.0f})"
            if self.slow_stale:
                text += "  · veraltet, Taster/›Zeitlupe neu‹"
        elif view == "mode":
            k = min(self.sel_mode, n - 1)
            v = phi[:, k]
            vals = v / max(np.abs(v).max(), 1e-12)
            text = f"Mode {k + 1}: {freqs[k]:.1f} Hz"
        elif view == "energy":
            e = np.sqrt(phi2[:, :n] @ (np.abs(z) ** 2))
            m = float(e.max(initial=0.0))
            self.escale = max(self.escale * 0.95, m, 1e-9)
            vals = e / self.escale
            diverging = False
            text = "Energieverteilung (RMS)"
        else:
            w = phi[:, :n] @ z.imag
            m = float(np.abs(w).max(initial=0.0))
            self.wscale = max(self.wscale * 0.95, m, 1e-9)
            vals = w / self.wscale
            text = "Schwingung (Momentaufnahme)"
        self.panel.itemconfig(self.view_text, text=text)

        lut = LUT_DIV if diverging else LUT_SEQ
        t = (np.clip(vals, -1, 1) + 1) / 2 if diverging else np.clip(vals, 0, 1)
        img = np.empty((GRID, GRID, 3), np.uint8)
        img[:] = self.bg_rgb
        img[mask] = lut[(t * 255).astype(np.int32)]
        pil = Image.fromarray(img[::-1]).resize((self.ts, self.ts), Image.BILINEAR)
        self.photo.paste(pil)

        if self.contour_src is not contour:
            self.contour_src = contour
            xy = [self.to_px(x, y) for x, y in contour[::4]]
            self.panel.coords(self.contour_id, *np.ravel(xy))
        for k, (o, tx) in self.markers.items():
            x, y = self.to_px(*eng.eff_points[k])
            r = 7
            self.panel.coords(o, x - r, y - r, x + r, y + r)
            self.panel.coords(tx, x, y)
        if self.touch:
            x, y = self.to_px(*self.touch)
            self.panel.coords(self.finger, x - 14, y - 14, x + 14, y + 14)
            self.panel.itemconfig(self.finger, state="normal")
        else:
            self.panel.itemconfig(self.finger, state="hidden")

    def set_ring(self, key, frac, color):
        ring = self.jacks[key][3]
        if abs(frac) < 0.01:
            self.panel.itemconfig(ring, state="hidden")
        else:
            self.panel.itemconfig(ring, state="normal", extent=-max(-359, min(359, frac * 359)), outline=color)

    def update_panel(self, now):
        for key in CV_KEYS:
            v = self.cv_now[key]
            self.set_ring(key, v / 5, "#ff9a3c" if v > 0 else "#38b6ff")
        self.set_ring("gate", 1.0 if now - self.gate_t < 0.12 else 0.0, "#ffe14d")
        self.set_ring("clock", 1.0 if now - self.clock_t < 0.12 else 0.0, "#ffe14d")
        self.set_ring("exc_in", min(1.0, self.eng.in_level * 4) if self.eng.in_stream else 0.0, "#c77dff")
        for key, val in (("x_out", self.last_touch[0]), ("y_out", self.last_touch[1])):
            self.set_ring(key, (val + 1) / 2, "#7bd88f")
        for key, src in MOD_OUTS.items():
            v = self.mod_val[src]
            self.set_ring(key, v, "#ff9a3c" if v >= 0 else "#38b6ff")
        for key, pk in (("out_l", self.peak[0]), ("out_r", self.peak[1])):
            self.set_ring(key, pk, "#ff4040" if pk >= 0.99 else "#7bd88f")

        for i in range(4):
            self.panel.itemconfig(self.led_ids[i], fill=led_color(self.led_value(i, now)))
            x, y, r, cap = self.btn_ids[i]
            held = (i + 1) in self.held
            self.panel.itemconfig(cap, fill="#5c5c5c" if held else "#262626",
                                  outline="#ff9a3c" if (i + 1) in self.latched else "#444")

    def led_value(self, i, now):
        mode = self.leds[i]
        eng = self.eng
        if mode == "seq" and (self.step_mode or eng.seq_running):
            on = eng.seq_steps[i]
            here = eng.seq_running and eng.seq_current == i
            if self.step_mode:  # steps on/off, the playing step blinks
                return (0.15 if (now * 8) % 1 < 0.5 else 1.0) if here else (1.0 if on else 0.0)
            return 1.0 if here and on else (0.5 if here else (0.2 if on else 0.0))
        if mode in ("seq", "button"):
            if (i + 1) in self.held:
                return 1.0
            bd = self.bindings.get(frozenset({i + 1}))
            t = bd and bd.get("touch")
            key = t and t["type"] == "param" and (t.get("y") or t.get("x"))
            if not key:
                return 0.0
            return 0.35 * to_norm(key, self.eng.p[key] if key in PARAMS else self.base[key])
        if mode == "strike":
            return max(0.0, 1 - (now - self.strike_t) / 0.15)
        if mode == "level_l":
            return float(min(1, self.peak[0]))
        if mode == "level_r":
            return float(min(1, self.peak[1]))
        if mode == "nonlin":
            return min(1.0, (self.energy > self.eng.p["tau"]).sum() / 10)
        if mode in ("lfo1", "lfo2"):
            return (self.mod_val[mode] + 1) / 2
        if mode in ("env1", "env2"):
            return self.mod_val[mode]
        if mode.startswith("param:"):
            key = mode[6:]
            return to_norm(key, self.eng.p[key] if key in PARAMS else self.base[key])
        return 0.0

    def update_analysis(self, db, n, freqs):
        tau = self.eng.p["tau"]
        segs = np.empty((n, 2, 2))
        segs[:, :, 0] = freqs[:, None]
        segs[:, 0, 1] = -80
        segs[:, 1, 1] = db[:n]
        self.mode_lines.set_segments(segs)
        self.mode_lines.set_color(np.where((self.energy[:n] > tau)[:, None], [[0.85, 0.33, 0.1, 1]],
                                           [[0.2, 0.4, 0.75, 1]]))
        lo, hi = freqs[0] * 0.8, freqs[-1] * 1.25
        if self.ax_modes.get_xlim() != (lo, hi) or self.ax_fall.get_ylim() != (0.5, n + 0.5):
            self.ax_modes.set_xlim(lo, hi)
            self.ax_fall.set_ylim(0.5, n + 0.5)
            self.mpl_bg = None
        tau_db = 10 * math.log10(tau)
        self.tau_line.set_ydata([tau_db, tau_db])
        self.tau_text.set_text(f"τ (darüber koppeln Moden): {(self.energy[:n] > tau).sum()} Modi")
        if self.view.get() == "mode":
            k = min(self.sel_mode, n - 1)
            self.sel_marker.set_data([freqs[k]], [22])
        else:
            self.sel_marker.set_data([], [])

        self.fall_img.set_data(self.hist[:n])
        self.fall_img.set_extent((-HIST * TICK_MS / 1000, 0, 0.5, n + 0.5))
        sc = self.eng.scope
        self.scope_l.set_ydata(sc[:, 0])
        self.scope_r.set_ydata(sc[:, 1])

        # blitting: axes/ticks are drawn once, only the data artists every frame
        if self.mpl_bg is None:
            self.mpl.draw()
            self.mpl_bg = self.mpl.copy_from_bbox(self.fig.bbox)
        self.mpl.restore_region(self.mpl_bg)
        for a in self.animated:
            self.fig.draw_artist(a)
        self.mpl.blit(self.fig.bbox)

    def sync_params(self):
        for key, var, lab, drag in self.sliders:
            if not drag["on"]:
                t = to_norm(key, self.base[key])
                if abs(var.get() - t) > 1e-6:
                    var.set(t)
            txt = fmt(self.base[key])
            eff = self.eng.p.get(key, self.base[key])
            if abs(eff - self.base[key]) > 1e-9 * max(1.0, abs(eff)):
                txt += f"  → {fmt(eff)}"
            lab.config(text=txt)


def to_lograte(hz):
    return (math.log(hz) - math.log(0.02)) / (math.log(10) - math.log(0.02))


def from_lograte(t):
    return math.exp(math.log(0.02) + t * (math.log(10) - math.log(0.02)))


def to_loggain(g):
    return (math.log(g) - math.log(1e-3)) / (math.log(1.0) - math.log(1e-3))


def from_loggain(t):
    return math.exp(math.log(1e-3) + t * (math.log(1.0) - math.log(1e-3)))


def led_color(v):
    v = float(np.clip(v, 0, 1))
    off, on = np.array([59, 13, 13]), np.array([255, 42, 42])
    r, g, b = (off + (on - off) * v).astype(int)
    return f"#{r:02x}{g:02x}{b:02x}"


def _lut(name):
    return (colormaps[name](np.linspace(0, 1, 256))[:, :3] * 255).astype(np.uint8)


LUT_DIV = _lut("RdBu_r")
LUT_SEQ = _lut("inferno")


def main():
    eng = Engine()
    print("Modell und Numba-Kernel bereit.")
    root = tk.Tk()
    app = App(root, eng)
    stream = None
    try:
        stream = sd.OutputStream(channels=2, samplerate=int(FS), callback=eng.callback)
        stream.start()
    except Exception as exc:
        messagebox.showwarning("Audio", f"Kein Audioausgang, nur Anzeige:\n{exc}")

    def close():
        app.running = False
        if stream is not None:
            stream.stop()
            stream.close()
        eng.set_input(False)
        root.destroy()

    root.protocol("WM_DELETE_WINDOW", close)
    app.tick()
    root.mainloop()


if __name__ == "__main__":
    main()
