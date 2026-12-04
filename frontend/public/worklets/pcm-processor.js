/**
 * AudioWorkletProcessor that captures mono microphone audio, downsamples
 * to 16,000 Hz when needed, and emits signed 16-bit little-endian PCM chunks.
 */
class PcmCaptureProcessor extends AudioWorkletProcessor {
  constructor() {
    super();
    this.targetSampleRate = 16000;
    this.chunkSize = 640; // 40ms at 16 kHz
    this.buffer = new Int16Array(this.chunkSize);
    this.bufferOffset = 0;
  }

  process(inputs) {
    const input = inputs[0];
    if (!input || input.length === 0 || !input[0]) {
      return true;
    }

    const channelData = input[0];
    const ratio = sampleRate / this.targetSampleRate;

    // Compute RMS for UI mic activity meter
    let sumSq = 0;
    for (let i = 0; i < channelData.length; i++) {
      sumSq += channelData[i] * channelData[i];
    }
    const rms = Math.sqrt(sumSq / channelData.length);

    if (Math.abs(ratio - 1) < 0.01) {
      for (let i = 0; i < channelData.length; i++) {
        this._pushSample(channelData[i], rms);
      }
    } else {
      const outputLength = Math.floor(channelData.length / ratio);
      for (let i = 0; i < outputLength; i++) {
        const srcIndex = i * ratio;
        const idx0 = Math.floor(srcIndex);
        const idx1 = Math.min(idx0 + 1, channelData.length - 1);
        const frac = srcIndex - idx0;
        const sample = channelData[idx0] * (1 - frac) + channelData[idx1] * frac;
        this._pushSample(sample, rms);
      }
    }

    return true;
  }

  _pushSample(floatSample, rms) {
    const clamped = Math.max(-1, Math.min(1, floatSample));
    const int16 = clamped < 0 ? clamped * 0x8000 : clamped * 0x7fff;
    this.buffer[this.bufferOffset++] = int16;

    if (this.bufferOffset >= this.chunkSize) {
      const out = this.buffer.slice(0);
      this.port.postMessage(
        { pcmBuffer: out.buffer, rms },
        [out.buffer]
      );
      this.bufferOffset = 0;
    }
  }
}

registerProcessor("pcm-capture-processor", PcmCaptureProcessor);
