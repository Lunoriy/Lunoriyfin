"""Finds opening and ending: the stretch of sound that two episodes of a season have in common."""
import subprocess

import numpy as np

RATE, STEP, SIZE = 8000, 1000, 4096   # one fingerprint every 125 ms


def prints(path, start, length):
    raw = subprocess.run(["nice", "ffmpeg", "-nostdin", "-v", "error", "-threads", "2", "-ss", str(max(0, start)), "-t", str(length), "-i", path, "-vn", "-sn", "-ac", "1", "-ar", str(RATE),
                          "-f", "s16le", "-"], capture_output=True).stdout
    sound = np.frombuffer(raw[:len(raw) // 2 * 2], "<i2").astype(np.float32)
    if len(sound) < SIZE * 4:
        return np.zeros(0, np.uint32)
    frames = np.lib.stride_tricks.sliding_window_view(sound, SIZE)[::STEP] * np.hanning(SIZE).astype(np.float32)
    power = np.abs(np.fft.rfft(frames, axis=1)) ** 2
    edges = np.unique(np.geomspace(300, 2800, 34) * SIZE / RATE).astype(int)
    bands = np.log1p(np.add.reduceat(power, edges, axis=1)[:, :33])
    change = np.diff(bands, axis=1)
    bits = (change[2:] - change[:-2]) > 0
    return (bits * (1 << np.arange(32, dtype=np.uint64))).sum(1).astype(np.uint32)


def common(a, b, least=45, most=125):
    """Longest stretch in which both sound the same, as (start in a, start in b, length) in seconds."""
    best = None
    if min(len(a), len(b)) < least * 8:
        return None
    for shift in range(-len(b) + least * 8, len(a) - least * 8):
        x, y = a[max(0, shift):], b[max(0, -shift):]
        n = min(len(x), len(y))
        same = np.bitwise_count(x[:n] ^ y[:n])
        if np.convolve(same[::8] < 11, np.ones(30), "valid").max(initial=0) < 20:   # quick look first
            continue
        good = np.convolve(same, np.ones(16) / 16, "same") < 11.5
        edges = np.flatnonzero(np.diff(np.concatenate([[0], good, [0]])))
        for s, e in zip(edges[::2], edges[1::2]):
            if e - s >= least * 8 and (not best or e - s > best[2]):
                best = (s + max(0, shift), s + max(0, -shift), e - s)
    return tuple(v / 8 for v in best) if best and best[2] <= most * 8 else None


def search(lib, ep):
    """Fills in intro and outro of one episode with the help of its neighbours. Returns True when something was found."""
    mates = [e for e in lib.episodes(ep["show"]) if e["season"] == ep["season"] and e["season"] and e["dur"] > 600]
    if ep["dur"] < 600 or len(mates) < 2:
        return False
    i = next((i for i, e in enumerate(mates) if e["id"] == ep["id"]), 0)
    near = [mates[j] for j in (i + 1, i - 1, i + 2, i - 2) if 0 <= j < len(mates)][:3]
    head = tail = None
    mine, last = prints(ep["path"], 0, 480), prints(ep["path"], ep["dur"] - 330, 330)
    for other in near:
        head = head or common(mine, prints(other["path"], 0, 480))
        tail = tail or common(last, prints(other["path"], other["dur"] - 330, 330))
        if head and tail:
            break
    begin = max(0, ep["dur"] - 330)
    lib.run("update episode set intro_a=?, intro_b=?, outro_a=?, marked=1 where id=?", head and head[0], head and head[0] + head[2], tail and begin + tail[0], ep["id"])
    return bool(head or tail)
