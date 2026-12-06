/**
 * AudioWorkletProcessor that buffers 24 kHz mono PCM chunks and plays them
 * continuously at the host AudioContext sample rate with instant clear on barge-in.
 */
class PcmPlaybackProcessor extends AudioWorkletProcessor {
  constructor() {
    super();
    this.inputSampleRate = 24000;
    this.ratio = this.inputSampleRate / sampleRate;
    // ~4 seconds circular ring buffer at host sampleRate
    this.bufferCapacity = Math.max(sampleRate * 4, 96000);
    this.ring = new Float32Array(this.bufferCapacity);
    this.readIndex = 0;
    this.writeIndex = 0;
    this.availableSamples = 0;
    this.prebufferSamples = Math.floor(sampleRate * 0.04); // 40ms jitter buffer
    this.started = false;

    this.port.onmessage = (event) => {
      const msg = event.data;
      if (!msg) return;
      if (msg.type === "clear") {
        this.readIndex = 0;
        this.writeIndex = 0;
        this.availableSamples = 0;
        this.started = false;
        return;
      }
      if (msg.type === "pcm" && msg.buffer) {
        this._enqueueInt16(new Int16Array(msg.buffer));
      }
    };
  }

  _enqueueInt16(int16) {
    if (int16.length === 0) return;
    if (Math.abs(this.ratio - 1) < 0.005) {
      for (let i = 0; i < int16.length; i++) {
        const s = int16[i] < 0 ? int16[i] / 0x8000 : int16[i] / 0x7fff;
        this._pushSample(s);
      }
      return;
    }

    const outLen = Math.floor(int16.length / this.ratio);
    for (let i = 0; i < outLen; i++) {
      const srcPos = i * this.ratio;
      const idx0 = Math.floor(srcPos);
      const idx1 = Math.min(idx0 + 1, int16.length - 1);
      const frac = srcPos - idx0;
      const s0 = int16[idx0] < 0 ? int16[idx0] / 0x8000 : int16[idx0] / 0x7fff;
      const s1 = int16[idx1] < 0 ? int16[idx1] / 0x8000 : int16[idx1] / 0x7fff;
      this._pushSample(s0 * (1 - frac) + s1 * frac);
    }
  }

  _pushSample(sample) {
    if (this.availableSamples >= this.bufferCapacity) {
      // Advance read pointer on overflow to keep newest audio
      this.readIndex = (this.readIndex + 1) % this.bufferCapacity;
      this.availableSamples--;
    }
    this.ring[this.writeIndex] = sample;
    this.writeIndex = (this.writeIndex + 1) % this.bufferCapacity;
    this.availableSamples++;
  }

  process(_inputs, outputs) {
    const output = outputs[0];
    if (!output || output.length === 0) {
      return true;
    }
    const channel = output[0];

    if (!this.started) {
      if (this.availableSamples < this.prebufferSamples) {
        channel.fill(0);
        return true;
      }
      this.started = true;
    }

    for (let i = 0; i < channel.length; i++) {
      if (this.availableSamples > 0) {
        channel[i] = this.ring[this.readIndex];
        this.readIndex = (this.readIndex + 1) % this.bufferCapacity;
        this.availableSamples--;
      } else {
        channel[i] = 0;
        this.started = false;
      }
    }

    return true;
  }
}

registerProcessor("pcm-playback-processor", PcmPlaybackProcessor);
