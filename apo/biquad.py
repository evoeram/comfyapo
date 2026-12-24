"""Biquad response math, matching Equalizer APO's filters/BiQuad.cpp.

alpha handling (as in BiQuad.cpp makeBiquad):
  Q given            -> alpha = sn / (2*Q)
  S given (shelves)  -> alpha = sn/2 * sqrt((A + 1/A)*(1/S - 1) + 2)
  bandwidth given    -> alpha = sn * sinh(ln2/2 * bw * omega/sn)
"""

import math

import numpy as np


def _coeffs(btype, f, gain_db, q, sr):
    if f <= 0 or f >= sr / 2:
        raise ValueError("freq out of range: %r" % f)
    if q <= 0:
        raise ValueError("Q must be positive")

    omega = 2 * math.pi * f / sr
    sn, cs = math.sin(omega), math.cos(omega)
    A = 10 ** (gain_db / 40.0)
    alpha = sn / (2.0 * q)
    beta = 2 * math.sqrt(A) * alpha

    if btype == "LP":
        b0, b1, b2 = (1 - cs) / 2, 1 - cs, (1 - cs) / 2
        a0, a1, a2 = 1 + alpha, -2 * cs, 1 - alpha
    elif btype == "HP":
        b0, b1, b2 = (1 + cs) / 2, -(1 + cs), (1 + cs) / 2
        a0, a1, a2 = 1 + alpha, -2 * cs, 1 - alpha
    elif btype == "BP":
        b0, b1, b2 = alpha, 0.0, -alpha
        a0, a1, a2 = 1 + alpha, -2 * cs, 1 - alpha
    elif btype == "NO":
        b0, b1, b2 = 1.0, -2 * cs, 1.0
        a0, a1, a2 = 1 + alpha, -2 * cs, 1 - alpha
    elif btype == "AP":
        b0, b1, b2 = 1 - alpha, -2 * cs, 1 + alpha
        a0, a1, a2 = 1 + alpha, -2 * cs, 1 - alpha
    elif btype == "PK":
        b0, b1, b2 = 1 + alpha * A, -2 * cs, 1 - alpha * A
        a0, a1, a2 = 1 + alpha / A, -2 * cs, 1 - alpha / A
    elif btype == "LS":
        b0 = A * ((A + 1) - (A - 1) * cs + beta)
        b1 = 2 * A * ((A - 1) - (A + 1) * cs)
        b2 = A * ((A + 1) - (A - 1) * cs - beta)
        a0 = (A + 1) + (A - 1) * cs + beta
        a1 = -2 * ((A - 1) + (A + 1) * cs)
        a2 = (A + 1) + (A - 1) * cs - beta
    elif btype == "HS":
        b0 = A * ((A + 1) + (A - 1) * cs + beta)
        b1 = -2 * A * ((A - 1) + (A + 1) * cs)
        b2 = A * ((A + 1) + (A - 1) * cs - beta)
        a0 = (A + 1) - (A - 1) * cs + beta
        a1 = 2 * ((A - 1) - (A + 1) * cs)
        a2 = (A + 1) - (A - 1) * cs - beta
    else:
        raise ValueError("unknown biquad type %r" % btype)

    return [b0 / a0, b1 / a0, b2 / a0], [1.0, a1 / a0, a2 / a0]


def butterworth_qs(order):
    """Section Q values for a Butterworth cascade of even order."""
    if order % 2 or order < 2:
        raise ValueError("order must be even and >= 2")
    return [1.0 / (2 * math.cos(math.pi * (2 * k + 1) / (2 * order)))
            for k in range(order // 2)]


def biquad_magnitude(b, a, freqs, sr):
    """|H(f)| for one biquad section."""
    z = np.exp(-2j * np.pi * np.asarray(freqs, dtype=float) / sr)
    return np.abs((b[0] + b[1] * z + b[2] * z ** 2) /
                  (a[0] + a[1] * z + a[2] * z ** 2))


def linkwitz_magnitude(f0, q0, fp, qp, freqs, sr):
    """Linkwitz transform: H(s) maps (s^2 + s*w0/q0 + w0^2) to wp version."""
    s = 2j * math.pi * np.asarray(freqs, dtype=float)
    w0, wp = 2 * math.pi * f0, 2 * math.pi * fp
    num = s ** 2 + s * w0 / q0 + w0 ** 2
    den = s ** 2 + s * wp / qp + wp ** 2
    return np.abs(num / den)


def parse_points(text):
    """Parse 'freq gain' pairs, one per line or ';'-separated."""
    pts = []
    for chunk in str(text or "").replace(";", "\n").split("\n"):
        chunk = chunk.strip()
        if not chunk or chunk.startswith("#"):
            continue
        parts = chunk.split()
        if len(parts) < 2:
            continue
        pts.append((float(parts[0]), float(parts[1])))
    return sorted(pts)


def graphic_eq_magnitude(points, freqs):
    """Approximation of APO GraphicEQ: gain interpolation in dB, log-freq."""
    if not points:
        return np.ones_like(np.asarray(freqs, dtype=float))
    xs = np.log10([p[0] for p in points])
    ys = [p[1] for p in points]
    xq = np.log10(np.asarray(freqs, dtype=float))
    gains = np.interp(xq, xs, ys)
    return 10 ** (gains / 20.0)
