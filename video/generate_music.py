from pathlib import Path
import math
import wave
import numpy as np

OUT = Path(r'D:\geminiwork\zhijie\video\zhijie_ambient_score.wav')
SR = 22050
SECONDS = 430
CHUNK = SR

# Dorian-leaning cinematic progression. Frequencies are intentionally simple,
# so the result reads as an original ambient score rather than a quotation.
CHORDS = [
    [36.71, 43.65, 55.00, 65.41, 82.41],  # D2 A2 D3 F3 A3
    [29.14, 43.65, 58.27, 73.42, 87.31],  # Bb1 F2 Bb2 D3 F3
    [43.65, 55.00, 65.41, 82.41, 98.00],  # F2 A2 C3 F3 G3
    [32.70, 48.99, 65.41, 73.42, 98.00],  # C2 G2 C3 D3 G3
]

def smooth_step(x):
    return x * x * (3.0 - 2.0 * x)

def make_chunk(start, n):
    t = (np.arange(n, dtype=np.float64) + start) / SR
    beat = t / 4.0
    chord_pos = (t / 18.0) % len(CHORDS)
    idx = np.floor(chord_pos).astype(int)
    frac = chord_pos - idx
    env = 0.85 + 0.15 * np.sin(2 * np.pi * t / 18.0)
    left = np.zeros(n, dtype=np.float64)
    right = np.zeros(n, dtype=np.float64)
    for j, chord in enumerate(CHORDS):
        mask = idx == j
        if not np.any(mask):
            continue
        local = frac[mask]
        fade = smooth_step(np.clip(local, 0.0, 1.0))
        next_chord = CHORDS[(j + 1) % len(CHORDS)]
        for k, f in enumerate(chord):
            f2 = next_chord[k]
            # Long pad tones with slight detune and slow breathing.
            tone = np.sin(2*np.pi*f*t[mask]) * (1.0-fade)
            tone += np.sin(2*np.pi*f2*t[mask]) * fade
            tone += 0.22*np.sin(2*np.pi*(f*0.997)*t[mask] + 0.4)
            tone *= 0.018 / (1.0 + 0.16*k)
            left[mask] += tone * (1.0 + 0.06*np.sin(2*np.pi*t[mask]/7.0 + k))
            right[mask] += tone * (1.0 + 0.06*np.cos(2*np.pi*t[mask]/8.0 + k))

    # Slow low-frequency pulse under chapter transitions.
    pulse = (0.5 + 0.5*np.sin(2*np.pi*beat)) ** 8
    bass = 0.035 * pulse * np.sin(2*np.pi*36.71*t)
    left += bass
    right += bass * 0.92

    # Sparse, glassy plucks every two bars, with exponentially decaying tails.
    notes = [73.42, 87.31, 110.00, 146.83, 164.81, 220.00]
    event = np.floor(t / 8.0)
    phase = t - event * 8.0
    note_idx = (event.astype(int) * 3 + 1) % len(notes)
    f = np.asarray(notes)[note_idx]
    pluck = np.sin(2*np.pi*f*phase) * np.exp(-phase*1.7)
    gate = (phase < 1.4).astype(float)
    pluck *= gate * 0.055
    left += pluck
    right += pluck * 0.74

    # Barely audible air texture.
    rng = np.random.default_rng(20261228 + start)
    noise = rng.normal(0, 1, n)
    noise = np.convolve(noise, np.ones(64)/64, mode='same') * 0.003
    left += noise
    right += noise * 0.8

    # Gentle global fade.
    fade_in = np.clip(t / 8.0, 0, 1)
    fade_out = np.clip((SECONDS - t) / 10.0, 0, 1)
    gain = fade_in * fade_out * env
    stereo = np.stack([left * gain, right * gain], axis=1)
    return np.clip(stereo, -0.9, 0.9)


def main():
    OUT.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(OUT), 'wb') as wf:
        wf.setnchannels(2)
        wf.setsampwidth(2)
        wf.setframerate(SR)
        for start in range(0, SECONDS * SR, CHUNK):
            n = min(CHUNK, SECONDS * SR - start)
            audio = (make_chunk(start, n) * 32767).astype(np.int16)
            wf.writeframes(audio.tobytes())
    print(OUT)
    print('seconds', SECONDS, 'sample_rate', SR)

if __name__ == '__main__':
    main()
