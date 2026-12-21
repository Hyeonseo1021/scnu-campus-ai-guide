// 키오스크 화면: 팀의 음성 대화(app.js의 WebSocket 규약)를 그대로 쓰고,
// 화면·픽셀 로봇·온톨로지 결과(지도·QR·추론 과정)를 덧붙인다.
const $ = id => document.getElementById(id);
const helper = $("avatar"), start = $("start"), stop = $("stop");
const question = $("question"), answer = $("answer"), error = $("error");
const esc = s => String(s).replace(/[&<>"']/g, c => ({"&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;"}[c]));
if (new URLSearchParams(location.search).get("kiosk") === "1") $("ops").hidden = true;

let socket, stream, context, playbackContext, node;
let state = "idle";
let pendingAudio = null, audioQueue = [], activeTurnId = null, player = null, playing = false;
let audioComplete = false, playbackStarted = false, playbackDoneSent = false, playbackEpoch = 0;
let currentTurnId = 0, bargeInAvailable = false, idleTimer = null, micOn = false;
let queuedText = null, lastTyped = null, greetingAudio = null, cardFor = null;  // cardFor: 글자·버튼으로 물은 질문
let typedWait = false;  // 글자·버튼으로 물은 뒤 답이 오기 전: 듣는 표정 대신 고민하는 표정
const SESSION_IDLE_MS = 60_000;
let lang = "ko";
const L = (ko, en) => lang === "en" ? en : ko;
const ROBOT = {idle: "idle", listening: "listen", user_speaking: "listen", thinking: "think", assistant_speaking: "talk"};

function setState(value) {
  state = value;
  if (value === "assistant_speaking") typedWait = false;
  window.PX?.setState(robotFace(value));
  clearTimeout(idleTimer);
  idleTimer = value === "listening" ? setTimeout(goHome, SESSION_IDLE_MS) : null;
  if (value === "listening" && queuedText) { const t = queuedText; queuedText = null; sendText(t); }
}

function robotFace(value) {
  if (greetingAudio) return "talk";
  if (typedWait && value !== "assistant_speaking") return "think";
  if ((value === "listening" || value === "user_speaking") && !micOn) return "idle";  // 마이크가 꺼져 있으면 듣는 척하지 않음
  return ROBOT[value] || "idle";
}

function sendControl(type, turnId = activeTurnId) {
  if (socket?.readyState === WebSocket.OPEN) socket.send(JSON.stringify({type, turn_id: turnId}));
}

function resetPlayback() {
  playbackEpoch += 1;
  if (player) { player.onended = null; try { player.stop(); } catch (_) {} player.disconnect(); }
  player = null; pendingAudio = null; audioQueue = []; activeTurnId = null;
  playing = false; audioComplete = false; playbackStarted = false; playbackDoneSent = false;
}

async function playNext() {
  if (playing || !playbackContext) return;
  if (!audioQueue.length) {
    if (audioComplete && !playbackDoneSent && activeTurnId !== null) { playbackDoneSent = true; sendControl("playback.done"); }
    return;
  }
  playing = true;
  const epoch = playbackEpoch, item = audioQueue.shift();
  try {
    const decoded = await playbackContext.decodeAudioData(item.slice(0));
    if (epoch !== playbackEpoch) return;
    const source = playbackContext.createBufferSource();
    source.buffer = decoded;
    source.connect(playbackContext.destination);
    source.onended = () => { if (epoch !== playbackEpoch) return; player = null; playing = false; playNext(); };
    player = source;
    source.start();
    if (!playbackStarted) { playbackStarted = true; sendControl("playback.started"); }
  } catch (cause) {
    if (epoch !== playbackEpoch) return;
    error.textContent = `음성을 재생할 수 없습니다: ${cause.message}`;
    sendControl("playback.failed");
    resetPlayback();
  }
}

// 대화 세션 열기. withMic=false 면 버튼·글자 질문만 (마이크 권한 없이)
async function begin(withMic = true) {
  error.textContent = "";
  try {
    if (!playbackContext) { playbackContext = new AudioContext(); await playbackContext.resume(); }
    if (withMic && !micOn) {
      stream = await navigator.mediaDevices.getUserMedia({audio: {echoCancellation: true, noiseSuppression: true, autoGainControl: false}});
      const echoSetting = stream.getAudioTracks()[0]?.getSettings?.().echoCancellation;
      bargeInAvailable = echoSetting === true || echoSetting === "all";
      context = new AudioContext({sampleRate: 16000});
      if (context.sampleRate !== 16000) throw new Error("16 kHz 오디오 입력을 사용할 수 없습니다.");
      await context.audioWorklet.addModule("/static/recorder-worklet.js");
      node = new AudioWorkletNode(context, "recorder-worklet");
      context.createMediaStreamSource(stream).connect(node);
      node.connect(context.destination);
      node.port.onmessage = ({data}) => {
        if (!greetingAudio && (state === "listening" || state === "user_speaking" || (state === "assistant_speaking" && bargeInAvailable))
          && socket?.readyState === WebSocket.OPEN && socket.bufferedAmount < 65536) socket.send(data);
      };
      micOn = true;
    }
    if (!socket || socket.readyState > WebSocket.OPEN) {
      socket = new WebSocket(`${location.protocol === "https:" ? "wss" : "ws"}://${location.host}/ws?lang=${lang}`);
      socket.binaryType = "arraybuffer";
      socket.onmessage = onMessage;
      socket.onerror = () => error.textContent = L("서버에 연결할 수 없습니다.", "Can't reach the server.");
      socket.onclose = end;
    }
    start.hidden = micOn; stop.hidden = !micOn;
  } catch (cause) {
    error.textContent = L(`마이크를 시작할 수 없습니다: ${cause.message}`, `Microphone unavailable: ${cause.message}`);
    end();
  }
}

function sendText(text) {
  text = text.trim(); if (!text) return;
  if (socket?.readyState === WebSocket.OPEN && state !== "idle") {
    resetPlayback();
    socket.send(JSON.stringify({type: "text.question", text}));
  } else { queuedText = text; begin(false); }
}

function onMessage(event) {
  if (typeof event.data !== "string") {
    if (!pendingAudio) return;
    audioQueue.push(event.data); pendingAudio = null; playNext(); return;
  }
  const m = JSON.parse(event.data);
  if (m.type === "state.changed") {
    if (m.turn_id < currentTurnId) return;
    currentTurnId = m.turn_id;
    setState(m.state);
    if (m.state === "user_speaking" || (m.state === "thinking" && !question.textContent)) {
      resetPlayback(); question.hidden = true; question.textContent = ""; answer.textContent = ""; error.textContent = "";
    }
  } else if (m.type === "turn.interrupted") { if (m.turn_id === currentTurnId) resetPlayback(); }
  else if (m.turn_id !== undefined && m.turn_id !== currentTurnId) return;
  else if (m.type === "transcript.final") { question.hidden = false; question.textContent = ` “${m.text}”`; answer.textContent = ""; if (m.text !== lastTyped) { closeModal(); cardFor = null; } lastTyped = null; }
  else if (m.type === "ontology.result") showOntology(m);
  else if (m.type === "answer.delta") answer.textContent += m.text;
  else if (m.type === "answer.final") { answer.textContent = m.text; if (typedWait) { typedWait = false; setState(state); } }
  else if (m.type === "audio.chunk") {
    if (activeTurnId !== null && activeTurnId !== m.turn_id) resetPlayback();
    activeTurnId = m.turn_id; pendingAudio = m;
  } else if (m.type === "audio.complete" && m.turn_id === activeTurnId) { audioComplete = true; playNext(); }
  else if (m.type === "audio.cancel" && m.turn_id === activeTurnId) resetPlayback();
  else if (m.type === "error") { error.textContent = m.message; typedWait = false; setState(state); }
}

function end() {
  sendControl("session.end");
  const s = socket; socket = null; s?.close();
  resetPlayback();
  currentTurnId = 0; bargeInAvailable = false; micOn = false; queuedText = null;
  node?.disconnect(); stream?.getTracks().forEach(t => t.stop()); context?.close(); playbackContext?.close();
  stream = context = playbackContext = node = null;
  start.hidden = false; stop.hidden = true;
  setState("idle");
}

/* ---------- 온톨로지 결과: 지도·QR·추론 과정 ---------- */
let MAP = null;
fetch("/campus/map").then(r => r.json()).then(d => {
  MAP = d;
  applyLang();
  $("foot").textContent = `데이터: ${d.school} 건물 ${d.buildings.length}곳·시설·부서·학과 (캠퍼스맵·홈페이지 2026-12 확인)`;
}).catch(() => {});

const INTENT = {LOCATION: "위치", HOURS: "운영시간", OPEN_NOW: "지금 열었나", CONTACT: "연락처", ROUTE: "길찾기",
  NEAREST: "가장 가까운 곳", PROCEDURE: "절차", PROCEDURE_WHERE: "담당 부서", CALENDAR: "학사일정", CONTENTS: "안에 있는 곳(추론)", PARTS: "소속 조직(추론)", WEEKEND_OPEN: "주말에 여는 곳(추론)", DESCRIBE: "소개", DOCUMENT: "문서 검색(RAG)", GREETING: "인사", EASTER_EGG: "이스터에그", PERSONAL: "개인정보", UNKNOWN: "알 수 없음"};
const KIND = {building: "건물", area: "구역", facility: "시설", department: "부서·학과", room: "강의실", procedure: "절차", calendar: "일정"};
const STATUS = {ok: "답함", clarify: "되물음", refused: "거절(개인정보)", unknown: "모름 → LLM으로 넘김", missing: "정보 없음"};
const kakao = (a, b) => `https://map.kakao.com/link/by/walk/${encodeURIComponent(a.name)},${a.lat},${a.lng}/${encodeURIComponent(b.name)},${b.lat},${b.lng}`;

function mapSvg(from, to) {
  const pts = MAP?.buildings || [from, to];
  const la = pts.map(p => p.lat), lo = pts.map(p => p.lng);
  const minLa = Math.min(...la), maxLa = Math.max(...la), minLo = Math.min(...lo), maxLo = Math.max(...lo);
  const cos = Math.cos(minLa * Math.PI / 180), W = 300, H = 230, pad = 16;
  const s = Math.min((W - 2 * pad) / ((maxLo - minLo) * cos || 1), (H - 2 * pad) / ((maxLa - minLa) || 1));
  const P = p => [pad + (p.lng - minLo) * cos * s, pad + (maxLa - p.lat) * s];
  const [x1, y1] = P(from), [x2, y2] = P(to);
  const dots = pts.map(p => { const [x, y] = P(p); return `<circle cx="${x.toFixed(1)}" cy="${y.toFixed(1)}" r="3.2" fill="#a9b9d0"/>`; }).join("");
  return `<svg viewBox="0 0 ${W} ${H}" role="img" aria-label="${esc(from.name)}에서 ${esc(to.name)}까지 지도">${dots}
    <line x1="${x1}" y1="${y1}" x2="${x2}" y2="${y2}" stroke="#ff5a36" stroke-width="3" stroke-dasharray="6 5"/>
    <circle cx="${x1}" cy="${y1}" r="7" fill="#1452b8" stroke="#fff" stroke-width="2.5"/><circle cx="${x2}" cy="${y2}" r="7" fill="#ff5a36" stroke="#fff" stroke-width="2.5"/>
    <text x="${x1 + 10}" y="${y1 + 4}" font-size="12" font-weight="700" fill="#1452b8">현재 위치</text>
    <text x="${x2 + 10}" y="${y2 + 4}" font-size="12" font-weight="700" fill="#c03a1c">${esc(to.code || "")} ${esc(to.name.replace(/\(.*?\)/g, ""))}</text></svg>`;
}
function qrSvg(url) {
  if (!window.qrcode) return "";
  const q = qrcode(0, "M"); q.addData(url); q.make();
  return q.createSvgTag({cellSize: 4, margin: 2, scalable: true});
}

// 이스터에그 화면 효과: 하트·꽃가루·음표·반짝이가 잠깐 떨어진다
function eggFx(kind) {
  const sets = {hearts: ["♥"], notes: ["♪", "♫", "♬"], spark: ["✦", "✧"], confetti: [""]};
  const colors = ["#ff5a36", "#2a6fde", "#17a673", "#ffb703", "#e5383b", "#8e44ad"];
  if (!sets[kind] || matchMedia("(prefers-reduced-motion: reduce)").matches) return;
  const layer = document.createElement("div");
  layer.className = "egg-layer";
  for (let i = 0; i < 46; i++) {
    const s = document.createElement("i");
    const ch = sets[kind][i % sets[kind].length];
    s.className = ch ? "egg-glyph" : "egg-paper";
    s.textContent = ch;
    s.style.left = Math.random() * 100 + "%";
    s.style.color = s.style.background = ch ? (kind === "hearts" ? "#ff5a6e" : colors[i % colors.length]) : colors[i % colors.length];
    if (ch) s.style.background = "none";
    s.style.fontSize = 18 + Math.random() * 26 + "px";
    s.style.animationDuration = 2.2 + Math.random() * 1.8 + "s";
    s.style.animationDelay = Math.random() * 0.8 + "s";
    s.style.setProperty("--drift", (Math.random() * 160 - 80) + "px");
    layer.appendChild(s);
  }
  document.body.appendChild(layer);
  setTimeout(() => layer.remove(), 5000);
}

function showOntology(m) {
  if (m.extra?.egg) eggFx(m.extra.egg);
  // 답은 언제나 위 말풍선에. 아래 팝업은 지도·QR 이 있을 때만 (가는 길, 원문, 홈페이지)
  const r = m.extra?.route;
  cardFor = null;
  let title = "", html = "";
  if (m.status !== "unknown" && r && r.from && r.to) {
    const url = kakao(r.from, r.to);
    const place = m.intent === "NEAREST" ? (m.entities || []).map(e => m.names?.[e]).find(Boolean) : "";
    title = L(`${place ? place + " · " : ""}${r.to.code || ""} ${r.to.name} 가는 길`.trim(), `Directions to ${place ? place + " · " : ""}${r.to.code || ""} ${r.to.name}`);
    html = `<div class="result"><div class="map">${mapSvg(r.from, r.to)}</div>
      <div class="qr"><div class="code">${qrSvg(url)}</div>${L("휴대폰으로 찍으면 카카오맵 도보 길찾기로 이어져요", "Scan with your phone for walking directions on Kakao Map")}<br><a href="${esc(url)}" target="_blank" rel="noopener">${L("링크 열기", "Open link")}</a></div></div>
      <p class="muted">${L(`약 ${r.meters}m · 걸어서 약 ${r.minutes}분 (건물 좌표로 잰 추정치)`, `About ${r.meters} m · about ${r.minutes} min walk (estimated from building coordinates)`)}</p>`;
  } else if (m.status !== "unknown" && m.extra?.doc && /^https:\/\//.test(m.extra.doc.url || "")) {
    const d = m.extra.doc;  // 문서 검색(RAG) 답: 긴 내용은 원문 QR 로 휴대폰에서 이어 읽기
    title = L("원문 보기", "Full page");
    html = `<div class="result"><p><b>${esc(d.title)}</b>${d.section ? "<br>" + esc(d.section) : ""}</p>
      <div class="qr"><div class="code">${qrSvg(d.url)}</div>${L("휴대폰으로 찍으면 원문이 열려요", "Scan to open the full page")}</div></div>`;
  } else if (m.status !== "unknown" && m.extra?.homepage && /^https:\/\//.test(m.extra.homepage)) {
    title = L("학과 홈페이지", "Department website");
    html = `<div class="result"><p>${L("홈페이지에서 사무실 위치를 확인할 수 있어요.", "Check the website for the office location.")}</p>
      <div class="qr"><div class="code">${qrSvg(m.extra.homepage)}</div>${L("홈페이지 QR", "Website QR")}</div></div>`;
  }
  if (html) openModal(title, html); else closeModal();
  showSteps(m);
}

// 추론 과정: [자료] 데이터에 적힌 사실, [역관계]/[연쇄]/[이행] OWL 공리로 추론기가 만든 사실
function reasoningHtml(lines) {
  const tag = {"자료": "data", "역관계": "rule", "연쇄": "rule", "이행": "rule", "하위클래스": "rule", "정의": "rule", "추론": "rule", "결과": "sum"};
  return `<ol class="reason">${lines.map(l => {
    const k = (l.match(/^\[(.+?)\]/) || [])[1] || "";
    return `<li class="${tag[k] || ""}"><span class="tag">${esc(k)}</span> ${esc(l.replace(/^\[.+?\]\s*/, ""))}</li>`;
  }).join("")}</ol>`;
}

function showSteps(m) {
  const ents = (m.entities || []).map(e => `<span class="tri"><span class="n">${esc(m.names?.[e] || e)}</span><span class="tag">${esc(KIND[m.kinds?.[e]] || m.kinds?.[e] || "")}</span></span>`).join("")
    || (m.intent === "NEAREST" ? "" : "<span class=\"muted\">없음</span>");
  const verified = m.violations?.length ? `<span class="bad">${esc(m.violations.join(", "))}</span>`
    : m.extra?.doc ? `<span class="ok">원문 대조 통과</span> <span class="muted">(근거 문장이 원문에 그대로 있음, 답의 숫자가 원문에 있음)</span>`
    : `<span class="ok">G1~G3 통과</span>`;
  $("steps").innerHTML = [
    ["질문", esc(question.textContent.replace(/^ “|”$/g, ""))],
    ["질문 이해", m.nlu?.by === "llm"
      ? `LLM이 판단 <span class="tag">${esc(m.nlu.intent || "")}</span>${(m.nlu.mentions || []).length ? ` · 이름: ${m.nlu.mentions.map(esc).join(", ")}` : ""}`
      : `규칙 파서${m.nlu?.why ? ` <span class="muted">(${esc(m.nlu.why)})</span>` : ""}`],
    ["의도", `${esc(INTENT[m.intent] || m.intent)} <span class="tag">${esc(m.intent)}</span>`],
    ["연결된 개체", ents],
    ["결과", esc(STATUS[m.status] || m.status)],
    ...(m.extra?.reasoning?.length ? [[m.extra?.doc ? "검색 범위(온톨로지)" : "OWL 추론", reasoningHtml(m.extra.reasoning)]] : []),
    ...(m.extra?.doc ? [["근거 문서(RAG)", `${esc(m.extra.doc.title)}${m.extra.doc.section ? " &gt; " + esc(m.extra.doc.section) : ""}`
      + `<br><span class="muted">“${esc(m.extra.doc.quote)}”</span>`]] : []),
    ["근거 검증", m.status === "unknown" ? "<span class=\"muted\">해당 없음</span>" : verified],
    ["출처", (m.sources || []).map(esc).join("<br>") || "<span class=\"muted\">-</span>"],
  ].map(([k, v]) => `<li><b>${k}</b><div>${v}</div></li>`).join("");
}

/* ---------- 버튼 ---------- */

const TILES = [
  {id: "route", t: ["길찾기", "Directions"], d: ["지도와 QR로 안내", "Map and QR"]},
  {id: "dept", t: ["건물·학과", "Buildings"], d: ["사무실 위치·전화", "Offices"]},
  {id: "amenity", t: ["편의시설", "Amenities"], d: ["가장 가까운 곳", "Nearest"]},
  {id: "chat", t: ["말 걸어 보기", "Say hi"], d: ["가볍게 대화", "Small talk"]},
];
const renderTiles = () => $("tiles").innerHTML = TILES.map(x => `<button class="tile" data-tile="${x.id}" aria-pressed="false"><b>${L(...x.t)}</b><span>${L(...x.d)}</span></button>`).join("");
renderTiles();
$("tiles").addEventListener("click", e => {
  const b = e.target.closest("[data-tile]"); if (!b) return;
  document.querySelectorAll(".tile").forEach(t => t.setAttribute("aria-pressed", t === b));
  const chips = list => `<div class="chips">${list.map(t => `<button class="chip" data-q="${esc(t[1])}">${esc(t[0])}</button>`).join("")}</div>`;
  const id = b.dataset.tile;
  if (id === "route") {
    const bs = (MAP?.buildings || []).filter(x => x.id !== MAP?.kiosk?.id).sort((a, c) => (a.code || "").localeCompare(c.code || "", "ko", {numeric: true}));
    openModal(L("어디로 갈까요?", "Where do you want to go?"), chips(bs.map(x => [`${x.code || ""} ${x.name.replace(/\(.*?\)/g, "")}`, `${x.name} 가는 길 알려줘`])));
  } else if (id === "amenity") {
    const AM = [["식당", "Cafeteria"], ["카페", "Café"], ["편의점", "Convenience store"], ["은행", "Bank"], ["복사실", "Copy room"], ["보건진료실", "Health center"], ["체력단련실", "Gym"]];
    openModal(L("무엇을 찾으세요?", "What are you looking for?"), chips(AM.map(([ko, en]) => [L(ko, en), `제일 가까운 ${ko}`])));
  } else if (id === "chat") {  // 이스터에그: 재치 있는 답(사실은 말하지 않음)과 기분에 맞춘 안내
    const EGG = ["너 누구야?", "노래 불러줘", "순천대 최고!", "배고파", "졸려"];
    openModal(L("AI 안내원에게 말 걸어 보기", "Say something to the guide"), chips(EGG.map(q => [q, q])));
  } else if (id === "dept") {
    openModal(L("건물·학과", "Buildings & departments"), `<p class="muted">${L("건물이나 학과 이름을 말하거나 입력해 주세요.", "Say or type a building or department name.")}</p>`);
  }
});
$("panel").addEventListener("click", e => { const b = e.target.closest("[data-q]"); if (b) ask(b.dataset.q); });

function ask(text) {
  text = text.trim(); if (!text) return;
  stopGreeting();
  question.hidden = false; question.textContent = ` “${text}”`; answer.textContent = "";
  closeModal(); lastTyped = cardFor = text;  // 지도·QR 팝업은 답에 그런 정보가 있을 때만 (showOntology)
  typedWait = true; window.PX?.setState("think");
  sendText(text);
}

/* ---------- 팝업 ---------- */
const kiosk = $("kioskScreen"), modal = $("modal");
function openModal(title, html) {
  $("mtitle").textContent = title; $("panel").innerHTML = html; modal.hidden = false; kiosk.classList.add("popup");
}
function closeModal() {
  modal.hidden = true; kiosk.classList.remove("popup"); document.querySelectorAll(".tile").forEach(t => t.setAttribute("aria-pressed", "false"));
}
$("mclose").addEventListener("click", closeModal);
modal.addEventListener("click", e => { if (e.target === modal) closeModal(); });

const greeting = () => L("안녕하세요! 무엇이 궁금하세요? 말하거나 아래 버튼을 눌러 보세요.", "Hello! What would you like to know? Speak, or tap a button below.");
function applyLang() {
  document.documentElement.lang = lang;
  $("ttl").textContent = L("국립순천대 캠퍼스 도우미", "SCNU Campus Guide");
  const k = MAP?.kiosk;
  $("here").textContent = k ? L(`지금 계신 곳: ${k.code ? k.code + " " : ""}${k.name}`, `You are at: ${k.code ? k.code + " " : ""}${k.name}`) : L("AI 안내원", "AI guide");
  $("who").textContent = L("AI 안내원", "AI guide");
  $("bigtxt").textContent = L("글자 크게", "Larger text");
  $("home").textContent = L("처음으로", "Home");
  start.textContent = L("말하기", "Speak"); stop.textContent = L("마이크 끄기", "Mic off");
  $("q").placeholder = L("또는 글자로 입력", "Or type here"); $("q").setAttribute("aria-label", L("질문", "Question"));
  $("askbtn").textContent = L("묻기", "Ask");
  $("mclose").textContent = L("닫기 ✕", "Close ✕");
  renderTiles();
  document.querySelectorAll("#langs button").forEach(x => x.setAttribute("aria-pressed", x.dataset.lang === lang));
}
// 환영 인사 음성: 화면을 누른 그 순간에 재생해야 브라우저가 막지 않음. 인사 중엔 마이크 입력을 보내지 않음
function playGreeting() {
  stopGreeting();
  const a = new Audio(`/tts/greeting?lang=${lang}`);
  greetingAudio = a;
  window.PX?.setState("talk");
  const done = () => { if (greetingAudio !== a) return; greetingAudio = null; window.PX?.setState(state === "idle" ? "idle" : "listen"); };
  a.onended = done; a.onerror = done;
  a.play().catch(done);
}
function stopGreeting() { const a = greetingAudio; greetingAudio = null; if (a) { a.onended = a.onerror = null; a.pause(); } }

function goHome() {
  typedWait = false; stopGreeting(); end(); closeModal(); question.hidden = true; $("steps").innerHTML = "";
  lang = "ko"; applyLang();  // 다음 사람을 위해 한국어로 되돌림
  answer.textContent = greeting(); kiosk.classList.add("intro");
  window.PX?.greet();
}
function startKiosk() {
  if (!kiosk.classList.contains("intro")) return;
  kiosk.classList.remove("intro"); answer.textContent = greeting();
  window.PX?.greet(); playGreeting(); begin(true);
}
// 시작 화면: 언어 버튼 말고 아무 곳이나 누르면 시작 (지금은 한국어만 동작)
$("langs").addEventListener("click", e => {
  e.stopPropagation();
  const b = e.target.closest("[data-lang]"); if (!b) return;
  lang = b.dataset.lang; applyLang();
});
document.querySelector(".stage").addEventListener("click", e => { if (kiosk.classList.contains("intro")) startKiosk(); });
$("ask").addEventListener("submit", e => { e.preventDefault(); const v = $("q").value; $("q").value = ""; ask(v); });
start.addEventListener("click", () => { window.PX?.greet(); begin(true); });
stop.addEventListener("click", end);
$("home").addEventListener("click", goHome);
$("bigtxt").addEventListener("click", () => { const on = $("kioskScreen").classList.toggle("big"); $("bigtxt").setAttribute("aria-pressed", on); });
setTimeout(() => window.PX?.greet(), 400);
