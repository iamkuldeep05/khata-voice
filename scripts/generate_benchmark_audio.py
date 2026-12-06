"""Generate reproducible 16 kHz clean & market-noise PCM audio for the 25 benchmark utterances."""

import asyncio
import json
import math
import os
import random
import struct
from pathlib import Path

from dotenv import load_dotenv
from google import genai
from google.genai import types

ROOT = Path(__file__).resolve().parents[1]
load_dotenv(ROOT / "backend" / ".env")

UTTERANCES_PATH = ROOT / "benchmarks" / "utterances.json"
CLEAN_DIR = ROOT / "benchmarks" / "audio" / "clean"
NOISY_DIR = ROOT / "benchmarks" / "audio" / "noisy"


def downsample_24k_to_16k(pcm_24k: bytes) -> bytes:
    """Linear-interpolation downsample from 24 kHz s16le mono to 16 kHz s16le mono."""
    count = len(pcm_24k) // 2
    if count < 2:
        return b""
    samples = struct.unpack(f"<{count}h", pcm_24k[: count * 2])
    out_count = int(count * 16000 / 24000)
    out_samples: list[int] = []
    ratio = 24000 / 16000  # 1.5
    for i in range(out_count):
        pos = i * ratio
        idx0 = int(pos)
        idx1 = min(idx0 + 1, count - 1)
        frac = pos - idx0
        val = int(samples[idx0] * (1.0 - frac) + samples[idx1] * frac)
        out_samples.append(max(-32768, min(32767, val)))
    return struct.pack(f"<{len(out_samples)}h", *out_samples)


def mix_market_noise(pcm_16k: bytes, seed: str, snr_db: float = 12.0) -> bytes:
    """Mix deterministic Indian kirana ambient noise (chatter + traffic hum) at target SNR."""
    count = len(pcm_16k) // 2
    if count == 0:
        return b""
    signal = struct.unpack(f"<{count}h", pcm_16k[: count * 2])
    sig_power = sum(s * s for s in signal) / count
    if sig_power <= 0:
        return pcm_16k

    rng = random.Random(seed)
    noise_raw: list[float] = []
    lp_state = 0.0
    for i in range(count):
        t = i / 16000.0
        # Low-frequency street/fan hum + pink-filtered chatter noise
        hum = 0.35 * math.sin(2 * math.pi * 110.0 * t) + 0.20 * math.sin(2 * math.pi * 220.0 * t)
        white = rng.uniform(-1.0, 1.0)
        lp_state = 0.85 * lp_state + 0.15 * white
        chatter = 1.4 * lp_state
        noise_raw.append(hum + chatter)

    noise_power = sum(n * n for n in noise_raw) / count
    target_noise_power = sig_power / (10.0 ** (snr_db / 10.0))
    scale = math.sqrt(target_noise_power / max(noise_power, 1e-9))

    mixed = [
        max(-32768, min(32767, int(signal[i] + noise_raw[i] * scale)))
        for i in range(count)
    ]
    return struct.pack(f"<{count}h", *mixed)


async def synthesize_utterance(
    client: genai.Client, model: str, text: str
) -> bytes:
    cfg = types.LiveConnectConfig(
        response_modalities=["AUDIO"],
        system_instruction=(
            "You are a text-to-speech reader simulating an Indian kirana shopkeeper. "
            "Read the user's exact Hindi, Hinglish, Tamil, or Tanglish sentence naturally once, with zero extra commentary."
        ),
        speech_config=types.SpeechConfig(
            voice_config=types.VoiceConfig(
                prebuilt_voice_config=types.PrebuiltVoiceConfig(
                    voice_name=os.getenv("GEMINI_VOICE", "Aoede")
                )
            )
        ),
    )
    chunks: list[bytes] = []
    async with client.aio.live.connect(model=model, config=cfg) as session:
        await session.send_realtime_input(
            text=f"Read aloud verbatim without adding or removing any words: {text}"
        )
        async for message in session.receive():
            if message.data:
                chunks.append(message.data)
    return downsample_24k_to_16k(b"".join(chunks))


async def main() -> None:
    CLEAN_DIR.mkdir(parents=True, exist_ok=True)
    NOISY_DIR.mkdir(parents=True, exist_ok=True)

    cases = json.loads(UTTERANCES_PATH.read_text(encoding="utf-8"))
    client = genai.Client(
        vertexai=True,
        project=os.environ["GOOGLE_CLOUD_PROJECT"],
        location=os.environ["GOOGLE_CLOUD_LOCATION"],
    )
    model = os.environ["GEMINI_LIVE_MODEL"]

    for idx, case in enumerate(cases, start=1):
        uid = case["id"]
        clean_path = CLEAN_DIR / f"{uid}.pcm"
        noisy_path = NOISY_DIR / f"{uid}.pcm"

        if not clean_path.exists() or clean_path.stat().st_size == 0:
            pcm_16k = await synthesize_utterance(client, model, case["utterance"])
            clean_path.write_bytes(pcm_16k)
            print(f"[{idx}/{len(cases)}] Synthesized {clean_path.name} ({len(pcm_16k)} bytes)")
        else:
            pcm_16k = clean_path.read_bytes()
            print(f"[{idx}/{len(cases)}] Reused {clean_path.name}")

        if not noisy_path.exists() or noisy_path.stat().st_size == 0:
            noisy_pcm = mix_market_noise(pcm_16k, seed=uid, snr_db=12.0)
            noisy_path.write_bytes(noisy_pcm)


if __name__ == "__main__":
    asyncio.run(main())
