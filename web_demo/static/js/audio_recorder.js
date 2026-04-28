const workletCode = `
class PCMProcessor extends AudioWorkletProcessor {
  constructor() {
    super();
    this.port.onmessage = (event) => {
      if (event.data === 'stop') {
        this.port.postMessage('prepare to stop');
        this.isStopped = true;
        if (this.buffer.length > 0 && this.buffer.length > this.targetSampleCount) {
          this.port.postMessage(new Int16Array(this.buffer));
          this.port.postMessage({ event: 'stopped' });
          this.buffer = [];
        }
      }
    };
    this.buffer = [];
    this.targetSampleCount = 1024;
  }

  process(inputs) {
    const input = inputs[0];
    if (input.length > 0) {
      const inputData = input[0];
      const samples = inputData.map(sample =>
        Math.max(-32768, Math.min(32767, Math.round(sample * 32767)))
      );
      this.buffer.push(...samples);

      while (this.buffer.length >= this.targetSampleCount) {
        const pcmData = this.buffer.splice(0, this.targetSampleCount);
        this.port.postMessage(new Int16Array(pcmData));
        this.port.postMessage({ event: 'sending' });
      }
    }
    return true;
  }
}

registerProcessor('pcm-processor', PCMProcessor);
`;

class PCMAudioRecorder {
  constructor() {
    this.audioContext = null;
    this.stream = null;
    this.mediaSource = null;
    this.processorNode = null;
    this.silentGain = null;
    this.audioCallback = null;
    this.workletLoaded = false;
  }

  async ensureAudioContext() {
    if (!this.audioContext || this.audioContext.state === "closed") {
      this.audioContext = new (window.AudioContext || window.webkitAudioContext)({ sampleRate: 16000 });
      this.mediaSource = null;
      this.workletLoaded = false;
    }
    if (this.audioContext.state === "suspended") {
      await this.audioContext.resume();
    }
  }

  async ensureWorkletLoaded() {
    if (this.workletLoaded) {
      return;
    }

    const blob = new Blob([workletCode], { type: "application/javascript" });
    const url = URL.createObjectURL(blob);
    try {
      await this.audioContext.audioWorklet.addModule(url);
      this.workletLoaded = true;
    } finally {
      URL.revokeObjectURL(url);
    }
  }

  async prepare(audioCallback = null) {
    if (audioCallback) {
      this.audioCallback = audioCallback;
    }

    await this.ensureAudioContext();
    await this.ensureWorkletLoaded();

    if (!this.stream) {
      this.stream = await navigator.mediaDevices.getUserMedia({ audio: true });
    }

    if (!this.mediaSource) {
      this.mediaSource = this.audioContext.createMediaStreamSource(this.stream);
    }
  }

  async start(audioCallback) {
    if (audioCallback) {
      this.audioCallback = audioCallback;
    }
    if (!this.audioCallback) {
      throw new Error("Recorder callback is required before start().");
    }

    await this.prepare(this.audioCallback);

    if (this.processorNode) {
      return;
    }

    this.processorNode = new AudioWorkletNode(this.audioContext, "pcm-processor");
    this.silentGain = this.audioContext.createGain();
    this.silentGain.gain.value = 0;

    this.processorNode.port.onmessage = (event) => {
      if (event.data instanceof Int16Array) {
        this.audioCallback?.(event.data);
      }
    };

    this.mediaSource.connect(this.processorNode);
    this.processorNode.connect(this.silentGain);
    this.silentGain.connect(this.audioContext.destination);
  }

  async stop() {
    if (this.processorNode) {
      try {
        this.processorNode.port.postMessage("stop");
      } catch (error) {
        console.debug("Recorder stop signal skipped:", error);
      }

      try {
        this.mediaSource?.disconnect(this.processorNode);
      } catch (error) {
        console.debug("Recorder source disconnect skipped:", error);
      }

      this.processorNode.disconnect();
      this.processorNode = null;
    }

    if (this.silentGain) {
      this.silentGain.disconnect();
      this.silentGain = null;
    }
  }

  async destroy() {
    await this.stop();

    if (this.stream) {
      this.stream.getTracks().forEach((track) => track.stop());
      this.stream = null;
    }

    if (this.audioContext && this.audioContext.state !== "closed") {
      await this.audioContext.close();
    }

    this.audioContext = null;
    this.mediaSource = null;
    this.workletLoaded = false;
  }
}

window.PCMAudioRecorder = PCMAudioRecorder;
