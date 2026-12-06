/**
 * Manages 16 kHz mono PCM microphone capture via AudioWorklet
 * and sample-accurate 24 kHz mono PCM playback via AudioWorklet ring buffer
 * with instant barge-in queue cancellation.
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
  private workletNode: AudioWorkletNode | null = null;
  private initPromise: Promise<void> | null = null;
  private readonly sampleRate = 24000;

  async init(): Promise<void> {
    if (this.workletNode) return;
    if (this.initPromise) return this.initPromise;

    this.initPromise = (async () => {
      const ctx = new AudioContext({ sampleRate: this.sampleRate });
      if (ctx.state === "suspended") {
        await ctx.resume();
      }
      await ctx.audioWorklet.addModule("/worklets/pcm-playback-processor.js");
      const node = new AudioWorkletNode(ctx, "pcm-playback-processor");
      node.connect(ctx.destination);
      this.context = ctx;
      this.workletNode = node;
    })();

    return this.initPromise;
  }

  enqueuePcm24k(pcmBytes: ArrayBuffer): void {
    if (pcmBytes.byteLength < 2) {
      return;
    }
    if (!this.workletNode) {
      void this.init().then(() => {
        this._postPcm(pcmBytes);
      });
      return;
    }
    if (this.context && this.context.state === "suspended") {
      void this.context.resume();
    }
    this._postPcm(pcmBytes);
  }

  private _postPcm(pcmBytes: ArrayBuffer): void {
    if (!this.workletNode) return;
    const evenLength = pcmBytes.byteLength - (pcmBytes.byteLength % 2);
    if (evenLength < 2) return;
    const copy = pcmBytes.slice(0, evenLength);
    this.workletNode.port.postMessage({ type: "pcm", buffer: copy }, [copy]);
  }

  interrupt(): void {
    if (this.workletNode) {
      this.workletNode.port.postMessage({ type: "clear" });
    }
  }

  async close(): Promise<void> {
    this.interrupt();
    if (this.workletNode) {
      this.workletNode.disconnect();
      this.workletNode = null;
    }
    if (this.context) {
      await this.context.close();
      this.context = null;
    }
    this.initPromise = null;
  }
}
