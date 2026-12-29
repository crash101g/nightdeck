// Nightdeck: the microphone page on a phone. WebRTC, straight to the computer: no outside server is asked for anything.
const $ = s => document.querySelector(s), code = location.hash.slice(1);
let context, stream, node, pc, channel, number = 0, muted = false, on = false, retry = 0, rtt = 0, top_ = 0, awake, busy = false;
history.replaceState(null, '', '/');  // the code works once and need not stay in the address
const bad = text => { $('#bad').textContent = text || ''; }, how = text => { if ($('#how').textContent !== text) $('#how').textContent = text; };
const post = async (path, data) => { const r = await fetch(path, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(data) }); const got = await r.json().catch(() => ({})); if (!r.ok) throw Object.assign(Error(got.error || 'The computer did not answer.'), { code: r.status }); return got; };
try { $('#name').value = localStorage.getItem('name') || ''; } catch {}
if (!navigator.mediaDevices?.getUserMedia || !window.AudioWorkletNode || !window.RTCPeerConnection) { bad('This browser cannot use the microphone here. Use an up-to-date Safari on iPhone, or Chrome on Android.'); $('#start').disabled = true; }

async function sound() {
  // the phone's own echo and noise tricks are made for calls: they add delay and eat singing
  stream = await navigator.mediaDevices.getUserMedia({ audio: { echoCancellation: false, noiseSuppression: false, autoGainControl: false, channelCount: 1, latency: { ideal: 0 } } });
  const track = stream.getAudioTracks()[0];
  track.onended = () => { if (on) sound().catch(oops); };  // a headset was unplugged, or a call came in
  if (!context) { context = new AudioContext({ latencyHint: 0 }); await context.audioWorklet.addModule('/phone-sound.js'); context.onstatechange = () => { if (on && context.state !== 'running' && !document.hidden) context.resume(); }; }
  await context.resume();
  node?.disconnect();
  node = new AudioWorkletNode(context, 'pack', { channelCount: 1, channelCountMode: 'explicit' });
  const silent = context.createGain(); silent.gain.value = 0;  // it has to lead somewhere, or Safari does not run it
  context.createMediaStreamSource(stream).connect(node).connect(silent).connect(context.destination);
  node.port.onmessage = ({ data }) => {
    top_ = Math.max(top_, data.top); number = (number + 1) >>> 0;
    if (muted || channel?.readyState !== 'open' || channel.bufferedAmount > 2600) return;  // late sound is worse than none
    const out = new Uint8Array(8 + data.box.byteLength), head = new DataView(out.buffer);
    head.setUint32(0, number, true); head.setUint16(4, Math.round(context.sampleRate / 10), true); out.set(new Uint8Array(data.box), 8); channel.send(out);
  };
}

async function connect() {
  if (busy || !on) return; busy = true; clearTimeout(retry);
  try {
    pc?.close(); const mine = pc = new RTCPeerConnection({ iceServers: [] });
    channel = pc.createDataChannel('mic', { ordered: false, maxRetransmits: 0 }); channel.binaryType = 'arraybuffer';
    channel.onopen = () => { how(muted ? 'Muted' : 'You are live'); tell(); };
    channel.onmessage = ({ data }) => { if (typeof data === 'string' && data[0] === 'p') { const ms = performance.now() - +data.slice(1); rtt = rtt ? rtt * .8 + ms * .2 : ms; } };
    pc.onconnectionstatechange = () => { if (pc === mine && /failed|disconnected|closed/.test(mine.connectionState)) again(); };
    await pc.setLocalDescription();
    await new Promise(done => { const look = () => mine.iceGatheringState === 'complete' && done(); mine.onicegatheringstatechange = look; look(); setTimeout(done, 2000); });
    const { answer } = await post('/offer', { sdp: mine.localDescription.sdp });
    await mine.setRemoteDescription({ type: 'answer', sdp: answer });
    retry = setTimeout(() => { if (pc === mine && mine.connectionState !== 'connected') again(); }, 8000);
  } catch (e) { if (e.code === 401) return ended('The computer ended this. Scan its code to join again.'); again(); }
  finally { busy = false; }
}
function again() { if (!on) return; how('Connecting again…'); clearTimeout(retry); retry = setTimeout(connect, 1000); }
const tell = () => { if (channel?.readyState === 'open') channel.send(JSON.stringify({ rtt: Math.round(rtt * 10) / 10, phone: Math.round(((context.baseLatency || 0) + (stream?.getAudioTracks()[0]?.getSettings().latency || 0)) * 1000), muted })); };
function ended(text) { on = false; clearTimeout(retry); pc?.close(); stream?.getTracks().forEach(t => t.stop()); context?.close(); context = null; awake?.release?.().catch(() => {}); $('#live').hidden = true; bad(text); }
function oops(e) { bad(e.name === 'NotAllowedError' ? 'The microphone is blocked. Allow it for this page in the browser’s settings, then load the page again.' : e.name === 'NotFoundError' ? 'No microphone was found.' : e.message); }
const wake = async () => { try { awake = await navigator.wakeLock?.request('screen'); } catch {} };

$('#start').onclick = async () => {
  bad(''); $('#start').disabled = true;
  try {
    await sound(); const name = $('#name').value.trim(); try { localStorage.setItem('name', name); } catch {}
    if (code) try { await post('/pair', { code, name: name || (/iPhone|iPad/.test(navigator.userAgent) ? 'iPhone' : /Android/.test(navigator.userAgent) ? 'Android phone' : 'Phone') }); } catch (e) { if (e.code !== 403) throw e; await post('/offer', { sdp: '' }).catch(x => { if (x.code === 401) throw e; }); }
    on = true; $('#join').hidden = true; $('#live').hidden = false; wake(); connect();
  } catch (e) { stream?.getTracks().forEach(t => t.stop()); oops(e); $('#start').disabled = false; }
};
$('#mic').onclick = () => { muted = !muted; $('#mic').setAttribute('aria-pressed', String(muted)); $('#mic').textContent = muted ? 'Muted' : 'On'; if (channel?.readyState === 'open') how(muted ? 'Muted' : 'You are live'); tell(); };
$('#leave').onclick = () => { post('/leave', {}).catch(() => {}); ended('You left. Scan the code on the computer to join again.'); };
document.addEventListener('visibilitychange', () => { if (document.hidden || !on) return; wake(); context?.resume(); if (stream?.getAudioTracks()[0]?.readyState === 'ended') sound().catch(oops); if (pc?.connectionState !== 'connected') connect(); });
setInterval(() => { if (channel?.readyState === 'open') channel.send('p' + performance.now()); }, 500);
setInterval(tell, 1000);
setInterval(() => { if (on) $('#delay').textContent = rtt ? `Wi-Fi alone: ${Math.max(1, Math.round(rtt / 2))} ms. Keep this page open.` : ''; }, 1000);
(function meter() { const l = Math.max(0, 1 + Math.log10(top_ + 1e-6) / 2.5); $('#bar i').style.width = 100 * l + '%'; $('#mic').style.setProperty('--l', muted ? 0 : l); top_ *= .88; requestAnimationFrame(meter); })();
