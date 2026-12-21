class RecorderWorklet extends AudioWorkletProcessor {
  constructor() {
    super();
    this.frame = new Int16Array(512);
    this.offset = 0;
  }
  process(inputs) {
    const samples = inputs[0]?.[0];
    if (!samples) return true;
    for (const value of samples) {
      const clipped = Math.max(-1, Math.min(1, value));
      this.frame[this.offset++] = clipped < 0 ? clipped * 32768 : clipped * 32767;
      if (this.offset === this.frame.length) {
        this.port.postMessage(this.frame.buffer, [this.frame.buffer]);
        this.frame = new Int16Array(512);
        this.offset = 0;
      }
    }
    return true;
  }
}
registerProcessor("recorder-worklet", RecorderWorklet);
