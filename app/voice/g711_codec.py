"""Pure-Python G.711 μ-law <-> PCM16 codec and 8k/16k/24k resampler.

Enables real Twilio Media Streams & Exotel WebSocket telephony bridging
without requiring C extensions or deprecated stdlib `audioop` (removed in Python 3.13+).
"""

from __future__ import annotations

import array

# Precomputed G.711 μ-law decode table (256 entries -> signed 16-bit PCM)
_ULAW_DECODE_TABLE: list[int] = []
for _u in range(256):
    _u_inv = ~_u & 0xFF
    _sign = _u_inv & 0x80
    _exp = (_u_inv >> 4) & 0x07
    _mant = _u_inv & 0x0F
    _sample = ((_mant << 3) + 0x84) << _exp
    _sample -= 0x84
    _ULAW_DECODE_TABLE.append(-_sample if _sign else _sample)

_ULAW_BIAS = 0x84
_ULAW_CLIP = 32635


def _linear_to_ulaw_sample(sample: int) -> int:
    sign = 0
    if sample < 0:
        sign = 0x80
        sample = -sample
    if sample > _ULAW_CLIP:
        sample = _ULAW_CLIP
    sample += _ULAW_BIAS

    exponent = 7
    exp_mask = 0x4000
    while exponent > 0 and not (sample & exp_mask):
        exponent -= 1
        exp_mask >>= 1

    mantissa = (sample >> (exponent + 3)) & 0x0F
    return (~(sign | (exponent << 4) | mantissa)) & 0xFF


def ulaw_to_pcm16(ulaw_bytes: bytes) -> bytes:
    """Decode 8-bit G.711 μ-law audio to 16-bit signed little-endian PCM."""
    out = array.array("h", (_ULAW_DECODE_TABLE[b] for b in ulaw_bytes))
    return out.tobytes()


def pcm16_to_ulaw(pcm_bytes: bytes) -> bytes:
    """Encode 16-bit signed little-endian PCM to 8-bit G.711 μ-law."""
    n = len(pcm_bytes) - (len(pcm_bytes) % 2)
    src = array.array("h")
    src.frombytes(pcm_bytes[:n])
    return bytes(_linear_to_ulaw_sample(s) for s in src)


def resample_pcm16(pcm_bytes: bytes, from_rate: int, to_rate: int) -> bytes:
    """Linear PCM16 resampler (e.g., 8 kHz Twilio <-> 16 kHz / 24 kHz Gemini Live)."""
    if from_rate == to_rate or len(pcm_bytes) < 2:
        return pcm_bytes
    n_bytes = len(pcm_bytes) - (len(pcm_bytes) % 2)
    src = array.array("h")
    src.frombytes(pcm_bytes[:n_bytes])
    n = len(src)
    if n == 0:
        return b""
    out_len = max(1, int(round(n * (to_rate / float(from_rate)))))
    dst = array.array("h", [0]) * out_len
    ratio = from_rate / float(to_rate)
    for i in range(out_len):
        pos = i * ratio
        idx = int(pos)
        if idx + 1 < n:
            frac = pos - idx
            val = src[idx] * (1.0 - frac) + src[idx + 1] * frac
        else:
            val = src[n - 1]
        dst[i] = max(-32768, min(32767, int(val)))
    return dst.tobytes()
