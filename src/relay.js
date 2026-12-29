// Nightdeck: the computer's end of WebRTC, in a window nobody sees. It hands each phone's packets to phones.py as they are.
const socket = new WebSocket(`ws://${location.host}/socket${location.search}`), phones = new Map();
socket.binaryType = 'arraybuffer';
const say = what => socket.readyState === 1 && socket.send(JSON.stringify(what));
function close(phone) { const pc = phones.get(phone); phones.delete(phone); pc?.close(); }
async function answer({ offer, phone, ticket }) {
  close(phone);
  const pc = new RTCPeerConnection({ iceServers: [] }); phones.set(phone, pc);
  pc.onconnectionstatechange = () => { if (phones.get(phone) === pc) say({ phone, state: pc.connectionState === 'connected' ? 'live' : pc.connectionState === 'connecting' ? 'joined' : 'away' }); };
  pc.ondatachannel = ({ channel }) => {
    channel.binaryType = 'arraybuffer';
    channel.onmessage = ({ data }) => {
      if (typeof data === 'string') { if (data.length > 500) return; if (data.startsWith('p')) channel.send(data); else say({ phone, about: data }); return; }
      if (data.byteLength > 4096) return;
      const out = new Uint8Array(data.byteLength + 1); out[0] = phone; out.set(new Uint8Array(data), 1); socket.send(out);
    };
  };
  await pc.setRemoteDescription({ type: 'offer', sdp: offer });
  await pc.setLocalDescription();
  await new Promise(done => { const look = () => pc.iceGatheringState === 'complete' && done(); pc.onicegatheringstatechange = look; look(); setTimeout(done, 3000); });
  say({ ticket, answer: pc.localDescription.sdp });
}
socket.onmessage = ({ data }) => { const what = JSON.parse(data); if (what.offer) answer(what).catch(() => close(what.phone)); else if (what.close) close(what.close); };
