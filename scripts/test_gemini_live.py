
import asyncio
import os
from pathlib import Path

from dotenv import load_dotenv
from google import genai
from google.genai import types

load_dotenv(
    Path(__file__).resolve().parents[1] / "backend" / ".env"
)

async def main():
    client = genai.Client(
        vertexai=True,
        project=os.environ["GOOGLE_CLOUD_PROJECT"],
        location=os.environ["GOOGLE_CLOUD_LOCATION"],
    )

    config = types.LiveConnectConfig(
        response_modalities=["AUDIO"],
        output_audio_transcription=types.AudioTranscriptionConfig(),
        speech_config=types.SpeechConfig(
            voice_config=types.VoiceConfig(
                prebuilt_voice_config=types.PrebuiltVoiceConfig(
                    voice_name="Aoede"
                )
            )
        ),
    )

    async with client.aio.live.connect(
        model=os.environ["GEMINI_LIVE_MODEL"],
        config=config,
    ) as session:

        print("SUCCESS: Gemini Live connected")

        await session.send_realtime_input(
            text="Say hello in Hindi and introduce yourself as Khata Voice."
        )

        audio_bytes = 0
        transcripts = []

        async for message in session.receive():
            if message.data:
                audio_bytes += len(message.data)

            content = message.server_content

            if content and content.output_transcription:
                transcripts.append(
                    content.output_transcription.text or ""
                )

        print("Response:", "".join(transcripts))
        print("Audio bytes received:", audio_bytes)

        if audio_bytes == 0:
            raise RuntimeError("No audio received")

        print("SUCCESS: Gemini Live audio received")


if __name__ == "__main__":
    asyncio.run(asyncio.wait_for(main(), timeout=60))
