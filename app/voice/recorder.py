"""Full-call MP3/WAV recorder mixing caller (16 kHz PCM16) and agent (24 kHz PCM16).

Adapted from sravani-voice-agent/server/recorder.py with:
- Jitter-free sequential playback cursors
- Interruption tail truncation
- Automatic ffmpeg discovery (falls back cleanly to WAV when ffmpeg is absent)
- Synthetic simulated-call audio generator so local simulator calls produce
  real playable recordings for CRM push verification.
"""

from __future__ import annotations

import array
import math
import os
import shutil
import subprocess
import tempfile
import time
import wave
from pathlib import Path

MIX_SR = 24000
USER_SR = 16000


def find_ffmpeg() -> str | None:
    on_path = shutil.which("ffmpeg")
    if on_path:
        return on_path
    local_app = os.getenv("LOCALAPPDATA", "")
    if local_app:
        pkg_root = Path(local_app) / "Microsoft" / "WinGet" / "Packages"
        if pkg_root.is_dir():
            for exe in pkg_root.rglob("ffmpeg.exe"):
                return str(exe)
    return None


def _resample_16k_to_24k(pcm_16k: bytes) -> array.array:
    src = array.array("h")
    src.frombytes(pcm_16k[: len(pcm_16k) - (len(pcm_16k) % 2)])
    n = len(src)
    if n == 0:
        return array.array("h")
    out_len = (n * 3) // 2
    dst = array.array("h", [0]) * out_len
    for i in range(out_len):
        pos = i * 2.0 / 3.0
        idx = int(pos)
        if idx + 1 < n:
            frac = pos - idx
            val = src[idx] * (1.0 - frac) + src[idx + 1] * frac
        else:
            val = src[n - 1]
        dst[i] = max(-32768, min(32767, int(val)))
    return dst


def generate_simulated_recording(call_id: str, recordings_dir: Path, turns_count: int = 6) -> str:
    """Create a clean, playable dual-tone conversational cadence WAV/MP3 for simulated calls."""
    recordings_dir.mkdir(parents=True, exist_ok=True)
    sr = 16000
    samples = array.array("h")

    # Gentle telephony ring-connect chirp + alternating warm speech-cadence tones
    def _append_tone(freq: float, dur_s: float, amp: int = 2400) -> None:
        n = int(sr * dur_s)
        for i in range(n):
            env = min(1.0, i / 400.0, (n - i) / 400.0)
            val = int(amp * env * math.sin(2.0 * math.pi * freq * i / sr))
            samples.append(val)

    def _append_silence(dur_s: float) -> None:
        samples.extend([0] * int(sr * dur_s))

    _append_tone(440.0, 0.18, 2200)
    _append_silence(0.12)
    _append_tone(523.25, 0.18, 2200)
    _append_silence(0.25)

    for idx in range(min(turns_count, 8)):
        freq = 330.0 if idx % 2 == 0 else 261.63
        _append_tone(freq, 0.22, 1600)
        _append_silence(0.18)

    wav_path = recordings_dir / f"{call_id}.wav"
    with wave.open(str(wav_path), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sr)
        wf.writeframes(samples.tobytes())

    return wav_path.name


class CallRecorder:
    """Records both sides of a live call and saves a single mixed MP3 (or WAV fallback)."""

    def __init__(self, call_id: str, recordings_dir: Path) -> None:
        self.call_id = call_id
        self.recordings_dir = recordings_dir
        self._t0 = time.monotonic()
        self._user_segments: list[tuple[int, array.array]] = []
        self._agent_segments: list[tuple[int, array.array]] = []
        self._user_cursor = 0
        self._agent_cursor = 0
        self._has_audio = False

    def _now_sample(self) -> int:
        return max(0, int((time.monotonic() - self._t0) * MIX_SR))

    def add_user_pcm16(self, pcm_16k: bytes) -> None:
        if not pcm_16k or len(pcm_16k) < 2:
            return
        samples = _resample_16k_to_24k(pcm_16k)
        if not samples:
            return
        now = self._now_sample()
        max_jitter_gap = int(0.12 * MIX_SR)
        if self._user_cursor > 0 and (now - self._user_cursor) < max_jitter_gap:
            start = self._user_cursor
        else:
            start = now
        self._user_segments.append((start, samples))
        self._user_cursor = start + len(samples)
        self._has_audio = True

    def add_agent_pcm16(self, pcm_24k: bytes) -> None:
        if not pcm_24k or len(pcm_24k) < 2:
            return
        samples = array.array("h")
        samples.frombytes(pcm_24k[: len(pcm_24k) - (len(pcm_24k) % 2)])
        if not samples:
            return
        now = self._now_sample()
        start = self._agent_cursor if self._agent_cursor > now else now
        self._agent_segments.append((start, samples))
        self._agent_cursor = start + len(samples)
        self._has_audio = True

    def truncate_agent_on_interrupt(self) -> None:
        cutoff = self._now_sample()
        if self._agent_cursor <= cutoff:
            return
        trimmed: list[tuple[int, array.array]] = []
        for start, seg in self._agent_segments:
            end = start + len(seg)
            if start >= cutoff:
                continue
            if end > cutoff:
                trimmed.append((start, seg[: cutoff - start]))
            else:
                trimmed.append((start, seg))
        self._agent_segments = trimmed
        self._agent_cursor = cutoff

    def save_audio(self) -> str | None:
        """Mix caller + agent audio into recordings/<call_id>.mp3 (or .wav if ffmpeg unavailable).

        Returns filename (e.g. 'call_xxx.mp3') or None if no audio was recorded.
        """
        if not self._has_audio:
            return None

        total_len = 0
        for start, seg in self._user_segments:
            total_len = max(total_len, start + len(seg))
        for start, seg in self._agent_segments:
            total_len = max(total_len, start + len(seg))
        if total_len == 0:
            return None

        mix = array.array("i", [0]) * total_len
        for start, seg in self._user_segments:
            for i, s in enumerate(seg):
                mix[start + i] += s
        for start, seg in self._agent_segments:
            for i, s in enumerate(seg):
                mix[start + i] += s

        out_pcm = array.array("h", [0]) * total_len
        for i, val in enumerate(mix):
            out_pcm[i] = max(-32768, min(32767, val))

        self.recordings_dir.mkdir(parents=True, exist_ok=True)
        mp3_path = self.recordings_dir / f"{self.call_id}.mp3"
        ffmpeg = find_ffmpeg()

        with tempfile.TemporaryDirectory() as tmpdir:
            wav_path = Path(tmpdir) / f"{self.call_id}.wav"
            with wave.open(str(wav_path), "wb") as wf:
                wf.setnchannels(1)
                wf.setsampwidth(2)
                wf.setframerate(MIX_SR)
                wf.writeframes(out_pcm.tobytes())

            if not ffmpeg:
                fallback = self.recordings_dir / f"{self.call_id}.wav"
                shutil.copy2(wav_path, fallback)
                return fallback.name

            subprocess.run(
                [
                    ffmpeg,
                    "-y",
                    "-loglevel",
                    "error",
                    "-i",
                    str(wav_path),
                    "-codec:a",
                    "libmp3lame",
                    "-qscale:a",
                    "4",
                    str(mp3_path),
                ],
                check=True,
                timeout=60,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
        return mp3_path.name
