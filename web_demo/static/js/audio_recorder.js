const workletCode = `
class PCMProcessor extends AudioWorkletProcessor {
  constructor() {
    super();
    this.isStopped = false;
    this.port.onmessage = (event) => {
      if (event.data === 'stop') {
        this.isStopped = true;
        if (this.buffer.length > 0) {
          this.port.postMessage(new Int16Array(this.buffer));
          this.buffer = [];
        }
        this.port.postMessage({ event: 'stopped' });
      }
    };
    this.buffer = [];
    this.targetSampleCount = 1024;
  }

  process(inputs) {
    if (this.isStopped) {
      return false;
    }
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
    this.pendingStopResolver = null;
    this.callbackChain = Promise.resolve();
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
        const pcmData = new Int16Array(event.data);
        this.callbackChain = this.callbackChain
          .catch((error) => {
            console.debug("Recorder callback chain recovered:", error);
          })
          .then(() => this.audioCallback?.(pcmData));
        return;
      }
      if (event.data && event.data.event === "stopped" && this.pendingStopResolver) {
        const resolve = this.pendingStopResolver;
        this.pendingStopResolver = null;
        this.callbackChain
          .catch((error) => {
            console.debug("Recorder callback chain recovered on stop:", error);
          })
          .finally(() => resolve());
      }
    };

    this.mediaSource.connect(this.processorNode);
    this.processorNode.connect(this.silentGain);
    this.silentGain.connect(this.audioContext.destination);
  }

  async stop() {
    if (this.processorNode) {
      await new Promise((resolve) => {
        let settled = false;
        const finish = () => {
          if (settled) {
            return;
          }
          settled = true;
          this.pendingStopResolver = null;
          resolve();
        };
        this.pendingStopResolver = finish;
        setTimeout(finish, 80);
        try {
          this.processorNode.port.postMessage("stop");
        } catch (error) {
          console.debug("Recorder stop signal skipped:", error);
          finish();
        }
      });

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

    this.callbackChain = Promise.resolve();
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
