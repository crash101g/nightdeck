// Plays the sound that comes over the network, in the device's audio thread. It keeps a little in store against hiccups, and runs
// a hair faster or slower to hold it there, because no two clocks are the same.
const SIZE = 1 << 18, MASK = SIZE - 1;  // frames, over 5 seconds
class Play extends AudioWorkletProcessor {
  constructor() {
    super(); this.l = new Float32Array(SIZE); this.r = new Float32Array(SIZE); this.end = 0; this.at = 0; this.want = 0.3 * 48000; this.going = false; this.gain = 0; this.mean = 0; this.n = 0; this.gaps = 0;
    this.port.onmessage = ({ data }) => {
      if (data === 'clear') { this.at = this.end; this.going = false; return; }
      const box = new Int16Array(data);
      for (let i = 0; i + 1 < box.length; i += 2) { const k = this.end++ & MASK; this.l[k] = box[i] / 32768; this.r[k] = box[i + 1] / 32768; }
      if (this.end - this.at > this.want + 48000) { this.at = this.end - this.want; this.gain = 0; this.mean = this.want; }  // too far behind
    };
  }
  read(box, k, f) { const a = box[(k - 1) & MASK], b = box[k & MASK], c = box[(k + 1) & MASK], d = box[(k + 2) & MASK]; return b + f * (c - a + f * (2 * a - 5 * b + 4 * c - d + f * (3 * (b - c) + d - a))) / 2; }
  process(inputs, [[l, r]]) {
    let store = this.end - this.at;
    if (!this.going && store >= this.want) { this.going = true; this.mean = store; }
    if (this.going) {
      this.mean += (store - this.mean) * 0.002;
      const step = 48000 / sampleRate * (1 + Math.max(-0.004, Math.min(0.004, (this.mean - this.want) / this.want * 0.01)));
      for (let i = 0; i < l.length; i++) {
        if (this.end - this.at < 4) { this.going = false; this.gain = 0; this.gaps++; this.want = Math.min(48000, this.want + 4800); break; }
        const k = Math.floor(this.at), f = this.at - k; this.gain = Math.min(1, this.gain + 0.002);
        l[i] = this.read(this.l, k, f) * this.gain; if (r) r[i] = this.read(this.r, k, f) * this.gain; this.at += step;
      }
    }
    if (++this.n % 100 === 0) this.port.postMessage({ store: (this.end - this.at) / 48000, gaps: this.gaps, going: this.going });
    return true;
  }
}
registerProcessor('play', Play);
