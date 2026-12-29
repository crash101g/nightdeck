// Collects the microphone's sound into packets of about 5 ms, in the phone's audio thread.
class Pack extends AudioWorkletProcessor {
  constructor() { super(); this.size = 256; this.box = new Int16Array(this.size); this.at = 0; this.top = 0; }
  process([[sound]]) {
    if (!sound) return true;
    for (let i = 0; i < sound.length; i++) {
      const x = Math.max(-1, Math.min(1, sound[i])); this.top = Math.max(this.top, Math.abs(x)); this.box[this.at++] = x * 32767;
      if (this.at === this.size) { this.port.postMessage({ box: this.box.buffer, top: this.top }, [this.box.buffer]); this.box = new Int16Array(this.size); this.at = 0; this.top = 0; }
    }
    return true;
  }
}
registerProcessor('pack', Pack);
