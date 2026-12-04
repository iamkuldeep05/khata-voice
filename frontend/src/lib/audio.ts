/**
 * Manages 16 kHz mono PCM microphone capture via AudioWorklet
 * and 24 kHz mono PCM playback with instant barge-in queue cancellation.
 */

export class AudioCaptureManager {
  private context: AudioContext | null = null;
  private stream: MediaStream | null = null;
  private sourceNode: MediaStreamAudioSourceNode | null = null;
  private workletNode: AudioWorkletNode | null = null;
  private muted = false;

  async start(
    onPcmChunk: (buffer: ArrayBuffer) => void,
    onMicLevel?: (rms: number) => void
  ): Promise<void> {
    if (this.context) {
      return;
    }

    this.stream = await navigator.mediaDevices.getUserMedia({
      audio: {
        channelCount: 1,
        echoCancellation: true,
        noiseSuppression: true,
        autoGainControl: true,
      },
    });

    this.context = new AudioContext({ sampleRate: 16000 });
    if (this.context.state === "suspended") {
      await this.context.resume();
    }

    await this.context.audioWorklet.addModule("/worklets/pcm-processor.js");

    this.sourceNode = this.context.createMediaStreamSource(this.stream);
    this.workletNode = new AudioWorkletNode(
      this.context,
      "pcm-capture-processor"
    );

    this.workletNode.port.onmessage = (event: MessageEvent) => {
      const { pcmBuffer, rms } = event.data as {
        pcmBuffer: ArrayBuffer;
        rms: number;
      };
      if (onMicLevel) {
        onMicLevel(this.muted ? 0 : rms);
      }
      if (!this.muted && pcmBuffer) {
        onPcmChunk(pcmBuffer);
      }
    };

    // Connect through a zero-gain sink so AudioWorklet keeps ticking without mic feedback.
    const silentGain = this.context.createGain();
    silentGain.gain.value = 0;
    this.sourceNode.connect(this.workletNode);
    this.workletNode.connect(silentGain);
    silentGain.connect(this.context.destination);
  }

  setMuted(muted: boolean): void {
    this.muted = muted;
  }

  async stop(): Promise<void> {
    if (this.workletNode) {
      this.workletNode.port.onmessage = null;
      this.workletNode.disconnect();
      this.workletNode = null;
    }
    if (this.sourceNode) {
      this.sourceNode.disconnect();
      this.sourceNode = null;
    }
    if (this.stream) {
      this.stream.getTracks().forEach((t) => t.stop());
      this.stream = null;
    }
    if (this.context) {
      await this.context.close();
      this.context = null;
    }
    this.muted = false;
  }
}

export class AudioPlaybackManager {
  private context: AudioContext | null = null;
  private nextStartTime = 0;
  private activeSources = new Set<AudioBufferSourceNode>();
  private readonly sampleRate = 24000;

  private ensureContext(): AudioContext {
    if (!this.context) {
      this.context = new AudioContext({ sampleRate: this.sampleRate });
    }
    if (this.context.state === "suspended") {
      void this.context.resume();
    }
    return this.context;
  }

  enqueuePcm24k(pcmBytes: ArrayBuffer): void {
    if (pcmBytes.byteLength < 2) {
      return;
    }

    const ctx = this.ensureContext();
    const view = new DataView(pcmBytes);
    const sampleCount = Math.floor(pcmBytes.byteLength / 2);
    const audioBuffer = ctx.createBuffer(1, sampleCount, this.sampleRate);
    const channel = audioBuffer.getChannelData(0);

    for (let i = 0; i < sampleCount; i++) {
      const sample = view.getInt16(i * 2, true);
      channel[i] = sample < 0 ? sample / 0x8000 : sample / 0x7fff;
    }

    const source = ctx.createBufferSource();
    source.buffer = audioBuffer;
    source.connect(ctx.destination);

    const now = ctx.currentTime;
    if (this.nextStartTime < now + 0.01) {
      this.nextStartTime = now + 0.02;
    }

    source.onended = () => {
      this.activeSources.delete(source);
    };

    this.activeSources.add(source);
    source.start(this.nextStartTime);
    this.nextStartTime += audioBuffer.duration;
  }

  interrupt(): void {
    for (const source of this.activeSources) {
      try {
        source.stop();
        source.disconnect();
      } catch {
        // Ignore sources that already completed
      }
    }
    this.activeSources.clear();
    if (this.context) {
      this.nextStartTime = this.context.currentTime;
    } else {
      this.nextStartTime = 0;
    }
  }

  async close(): Promise<void> {
    this.interrupt();
    if (this.context) {
      await this.context.close();
      this.context = null;
    }
  }
}
