const assert = require("node:assert/strict");
const fs = require("node:fs");
const vm = require("node:vm");

const elements = new Map();
const played = [];
const controls = [];
const socket = {
  readyState: 1,
  send(value) { controls.push(JSON.parse(value)); },
};
const playbackContext = {
  destination: {},
  async decodeAudioData(data) { return {id: new Uint8Array(data)[0]}; },
  createBufferSource() {
    return {
      buffer: null,
      onended: null,
      connect() {},
      disconnect() {},
      start() {
        played.push(this.buffer.id);
        setTimeout(() => this.onended?.(), 10);
      },
      stop() {},
    };
  },
};
const context = vm.createContext({
  document: {
    querySelector(selector) {
      if (!elements.has(selector)) elements.set(selector, {textContent: "", className: "", hidden: false, addEventListener() {}});
      return elements.get(selector);
    },
  },
  WebSocket: {OPEN: 1},
  setTimeout,
  clearTimeout,
  testSocket: socket,
  testPlaybackContext: playbackContext,
});
vm.runInContext(fs.readFileSync("web/app.js", "utf8"), context);
vm.runInContext("socket = testSocket; playbackContext = testPlaybackContext;", context);

function message(data) {
  const event = typeof data === "object" && data instanceof ArrayBuffer
    ? {data}
    : {data: JSON.stringify(data)};
  context.event = event;
  vm.runInContext("onMessage(event)", context);
}

async function waitFor(predicate) {
  const deadline = Date.now() + 500;
  while (!predicate()) {
    if (Date.now() >= deadline) throw new Error("Playback did not finish within 500 ms");
    await new Promise(resolve => setTimeout(resolve, 5));
  }
}

async function main() {
  message({type: "state.changed", state: "assistant_speaking", turn_id: 1});
  message({type: "audio.chunk", turn_id: 1, sequence: 0});
  message(Uint8Array.of(1).buffer);
  message({type: "audio.chunk", turn_id: 1, sequence: 1});
  message(Uint8Array.of(2).buffer);
  message({type: "audio.complete", turn_id: 1});
  await waitFor(() => controls.some(item => item.type === "playback.done"));
  assert.deepEqual(played, [1, 2]);
  assert.deepEqual(controls.map(item => item.type), ["playback.started", "playback.done"]);
  assert.deepEqual(controls.map(item => item.turn_id), [1, 1]);

  controls.length = 0;
  played.length = 0;
  message({type: "state.changed", state: "user_speaking", turn_id: 2});
  message({type: "state.changed", state: "assistant_speaking", turn_id: 2});
  message({type: "audio.chunk", turn_id: 2, sequence: 0});
  message(Uint8Array.of(3).buffer);
  message({type: "audio.chunk", turn_id: 2, sequence: 1});
  message(Uint8Array.of(4).buffer);
  await new Promise(resolve => setTimeout(resolve, 1));
  message({type: "turn.interrupted", turn_id: 2});
  message({type: "state.changed", state: "user_speaking", turn_id: 3});
  message({type: "answer.delta", turn_id: 2, text: "오래된 답"});
  message({type: "answer.delta", turn_id: 3, text: "새 답"});
  await new Promise(resolve => setTimeout(resolve, 20));
  assert.deepEqual(played, [3]);
  assert.equal(controls.some(item => item.type === "playback.done"), false);
  assert.equal(elements.get("#answer").textContent, "새 답");
  console.log("Playback queue and completion: OK");
}

main().catch(error => { console.error(error); process.exitCode = 1; });
