const helper = document.querySelector("#helper");
const start = document.querySelector("#start");
const stop = document.querySelector("#stop");
const question = document.querySelector("#question");
const answer = document.querySelector("#answer");
const error = document.querySelector("#error");
let socket, stream, context, playbackContext, node;
let state = "idle";
let pendingAudio = null;
let audioQueue = [];
let activeTurnId = null;
let player = null;
let playing = false;
let audioComplete = false;
let playbackStarted = false;
let playbackDoneSent = false;
let playbackEpoch = 0;
let currentTurnId = 0;
let bargeInAvailable = false;
let idleTimer = null;
const SESSION_IDLE_MS = 60_000;

function setState(value) {
  state = value;
  helper.className = `helper ${value}`;
  clearTimeout(idleTimer);
  idleTimer = value === "listening" ? setTimeout(end, SESSION_IDLE_MS) : null;
}

function sendControl(type, turnId = activeTurnId) {
  if (socket?.readyState === WebSocket.OPEN) {
    socket.send(JSON.stringify({type, turn_id: turnId}));
  }
}

function resetPlayback() {
  playbackEpoch += 1;
  if (player) {
    player.onended = null;
    try { player.stop(); } catch (_) { /* 이미 재생이 끝난 경우 */ }
    player.disconnect();
  }
  player = null;
  pendingAudio = null;
  audioQueue = [];
  activeTurnId = null;
  playing = false;
  audioComplete = false;
  playbackStarted = false;
  playbackDoneSent = false;
}

async function playNext() {
  if (playing || !playbackContext) return;
  if (!audioQueue.length) {
    if (audioComplete && !playbackDoneSent && activeTurnId !== null) {
      playbackDoneSent = true;
      sendControl("playback.done");
    }
    return;
  }

  playing = true;
  const epoch = playbackEpoch;
  const item = audioQueue.shift();
  try {
    const decoded = await playbackContext.decodeAudioData(item.slice(0));
    if (epoch !== playbackEpoch) return;
    const source = playbackContext.createBufferSource();
    source.buffer = decoded;
    source.connect(playbackContext.destination);
    source.onended = () => {
      if (epoch !== playbackEpoch) return;
      player = null;
      playing = false;
      playNext();
    };
    player = source;
    source.start();
    if (!playbackStarted) {
      playbackStarted = true;
      sendControl("playback.started");
    }
  } catch (cause) {
    if (epoch !== playbackEpoch) return;
    error.textContent = `음성을 재생할 수 없습니다: ${cause.message}`;
    sendControl("playback.failed");
    resetPlayback();
  }
}

async function begin() {
  error.textContent = "";
  try {
    stream = await navigator.mediaDevices.getUserMedia({audio:{echoCancellation:true,noiseSuppression:true,autoGainControl:false}});
    const echoSetting = stream.getAudioTracks()[0]?.getSettings?.().echoCancellation;
    bargeInAvailable = echoSetting === true || echoSetting === "all";
    if (!bargeInAvailable) error.textContent = "에코 제거를 확인할 수 없어 답변 중 끼어들기를 사용하지 않습니다.";
    context = new AudioContext({sampleRate:16000});
    if (context.sampleRate !== 16000) throw new Error("16 kHz 오디오 입력을 사용할 수 없습니다.");
    playbackContext = new AudioContext();
    await playbackContext.resume();
    await context.audioWorklet.addModule("/static/recorder-worklet.js");
    node = new AudioWorkletNode(context,"recorder-worklet");
    const source = context.createMediaStreamSource(stream);
    source.connect(node);
    node.connect(context.destination);
    node.port.onmessage = ({data}) => {
      if ((state === "listening" || state === "user_speaking" || (state === "assistant_speaking" && bargeInAvailable)) && socket?.readyState === WebSocket.OPEN && socket.bufferedAmount < 65536) socket.send(data);
    };
    socket = new WebSocket(`ws://${location.host}/ws`);
    socket.binaryType = "arraybuffer";
    socket.onmessage = onMessage;
    socket.onerror = () => error.textContent = "서버에 연결할 수 없습니다.";
    socket.onclose = end;
    start.hidden = true;
    stop.hidden = false;
  } catch (cause) {
    error.textContent = `마이크를 시작할 수 없습니다: ${cause.message}`;
    end();
  }
}

function onMessage(event) {
  if (typeof event.data !== "string") {
    if (!pendingAudio) return;
    audioQueue.push(event.data);
    pendingAudio = null;
    playNext();
    return;
  }

  const message = JSON.parse(event.data);
  if (message.type === "state.changed") {
    if (message.turn_id < currentTurnId) return;
    currentTurnId = message.turn_id;
    setState(message.state);
    if (message.state === "user_speaking") {
      resetPlayback();
      question.textContent = "";
      answer.textContent = "";
      error.textContent = bargeInAvailable ? "" : "에코 제거를 확인할 수 없어 답변 중 끼어들기를 사용하지 않습니다.";
    }
  } else if (message.type === "turn.interrupted") {
    if (message.turn_id === currentTurnId) resetPlayback();
  } else if (message.turn_id !== undefined && message.turn_id !== currentTurnId) return;
  else if (message.type === "transcript.final") question.textContent = message.text;
  else if (message.type === "answer.delta") answer.textContent += message.text;
  else if (message.type === "answer.final") answer.textContent = message.text;
  else if (message.type === "audio.chunk") {
    if (activeTurnId !== null && activeTurnId !== message.turn_id) resetPlayback();
    activeTurnId = message.turn_id;
    pendingAudio = message;
  } else if (message.type === "audio.complete" && message.turn_id === activeTurnId) {
    audioComplete = true;
    playNext();
  } else if (message.type === "audio.cancel" && message.turn_id === activeTurnId) resetPlayback();
  else if (message.type === "error") error.textContent = message.message;
}

function end() {
  sendControl("session.end");
  socket?.close();
  resetPlayback();
  currentTurnId = 0;
  bargeInAvailable = false;
  node?.disconnect();
  stream?.getTracks().forEach(track => track.stop());
  context?.close();
  playbackContext?.close();
  socket = stream = context = playbackContext = node = null;
  start.hidden = false;
  stop.hidden = true;
  setState("idle");
}

start.addEventListener("click", begin);
stop.addEventListener("click", end);
