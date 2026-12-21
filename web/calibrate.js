"use strict";

const TRIAL_MS = 4000;
const GATE_FRAMES = 4;
const CURRENT_THRESHOLD = 0.012;
const micStart = document.querySelector("#mic-start");
const micStop = document.querySelector("#mic-stop");
const nearButton = document.querySelector("#near");
const farButton = document.querySelector("#far");
const resetButton = document.querySelector("#reset");
const micSettings = document.querySelector("#mic-settings");
const level = document.querySelector("#level");
const levelValue = document.querySelector("#level-value");
const status = document.querySelector("#status");
const recommendation = document.querySelector("#recommendation");
const results = {
  near: document.querySelector("#near-results"),
  far: document.querySelector("#far-results"),
};
const trials = {near: [], far: []};
let stream = null;
let context = null;
let source = null;
let node = null;
let trial = null;
let trialTimeout = null;
let displayFrames = 0;

function formatRms(value) {
  return value.toFixed(4);
}

function describeSetting(value) {
  if (value === true) return "켜짐";
  if (value === false) return "꺼짐";
  return "확인 불가";
}

function updateButtons() {
  micStart.disabled = Boolean(stream);
  micStop.disabled = !stream;
  nearButton.disabled = !stream || Boolean(trial);
  farButton.disabled = !stream || Boolean(trial);
}

function renderResults() {
  for (const kind of ["near", "far"]) {
    results[kind].replaceChildren(...trials[kind].map((value) => {
      const item = document.createElement("li");
      item.textContent = `연속 128ms 음량 ${formatRms(value)} · 현재 기준 ${value >= CURRENT_THRESHOLD ? "통과" : "미달"}`;
      return item;
    }));
  }
  const result = CalibrationMath.recommendThreshold(trials.near, trials.far);
  if (result.status === "need_more") {
    recommendation.textContent = "가까운 말과 먼 말을 각각 2번 이상 측정하면 비교 결과가 나옵니다.";
  } else if (result.status === "quiet") {
    recommendation.textContent = `가까운 말의 최저 음량이 ${formatRms(result.nearMinimum)}로 매우 작습니다. 마이크 위치와 입력 장치를 먼저 확인하세요.`;
  } else if (result.status === "overlap") {
    recommendation.textContent = `음량이 겹칩니다. 가까운 말 최저 ${formatRms(result.nearMinimum)}, 먼 말 최고 ${formatRms(result.farMaximum)}입니다. 음량 기준만으로는 구분하기 어려워 마이크 방향과 위치를 바꿔 다시 측정해야 합니다.`;
  } else {
    recommendation.textContent = `추천 입력 기준 ${formatRms(result.threshold)} (현재 ${formatRms(CURRENT_THRESHOLD)}). 가까운 말 최저 ${formatRms(result.nearMinimum)}, 먼 말 최고 ${formatRms(result.farMaximum)}입니다. 추천값을 알려주시면 서버 설정에 반영할 수 있습니다.`;
  }
}

function frameRms(buffer) {
  const samples = new Int16Array(buffer);
  let squareSum = 0;
  for (const sample of samples) {
    const normalized = sample / 32768;
    squareSum += normalized * normalized;
  }
  return Math.sqrt(squareSum / samples.length);
}

function onAudioFrame({data}) {
  const rms = frameRms(data);
  if (++displayFrames % 4 === 0) {
    level.value = Math.min(rms, Number(level.max));
    levelValue.textContent = formatRms(rms);
  }
  if (trial) trial.levels.push(rms);
}

function finishTrial() {
  if (!trial) return;
  const finished = trial;
  trial = null;
  trialTimeout = null;
  updateButtons();
  if (finished.levels.length < GATE_FRAMES) {
    status.textContent = "마이크 프레임을 받지 못했습니다. 다시 측정하세요.";
    return;
  }
  const measured = CalibrationMath.sustainedPeak(finished.levels, GATE_FRAMES);
  trials[finished.kind].push(measured);
  status.textContent = `${finished.kind === "near" ? "가까운 말" : "먼 말"} 측정 완료: ${formatRms(measured)}`;
  renderResults();
}

function beginTrial(kind) {
  if (!stream || trial) return;
  trial = {kind, levels: []};
  status.textContent = `${kind === "near" ? "화면 앞 30~50cm" : "화면에서 1~2m 거리"}에서 지금부터 4초 동안 평소 목소리로 말하세요.`;
  updateButtons();
  trialTimeout = setTimeout(finishTrial, TRIAL_MS);
}

function stopMicrophone() {
  clearTimeout(trialTimeout);
  trialTimeout = null;
  trial = null;
  node?.disconnect();
  source?.disconnect();
  stream?.getTracks().forEach((track) => track.stop());
  context?.close();
  stream = context = source = node = null;
  level.value = 0;
  levelValue.textContent = "0.0000";
  micSettings.textContent = "";
  status.textContent = "마이크를 껐습니다. 측정값은 이 화면을 닫을 때까지 남습니다.";
  updateButtons();
}

async function startMicrophone() {
  status.textContent = "마이크를 준비하는 중입니다.";
  try {
    stream = await navigator.mediaDevices.getUserMedia({audio: {
      echoCancellation: true,
      noiseSuppression: true,
      autoGainControl: false,
    }});
    context = new AudioContext({sampleRate: 16000});
    if (context.sampleRate !== 16000) throw new Error("16 kHz 오디오 입력을 사용할 수 없습니다.");
    await context.audioWorklet.addModule("/static/recorder-worklet.js");
    node = new AudioWorkletNode(context, "recorder-worklet");
    source = context.createMediaStreamSource(stream);
    source.connect(node);
    node.connect(context.destination);
    node.port.onmessage = onAudioFrame;
    const settings = stream.getAudioTracks()[0]?.getSettings?.() || {};
    micSettings.textContent = `자동 음량 조절: ${describeSetting(settings.autoGainControl)} · 소음 억제: ${describeSetting(settings.noiseSuppression)} · 에코 제거: ${describeSetting(settings.echoCancellation)}`;
    status.textContent = "마이크 준비 완료. 가까운 말부터 측정하세요.";
    updateButtons();
  } catch (cause) {
    stopMicrophone();
    status.textContent = `마이크를 사용할 수 없습니다: ${cause.message}`;
  }
}

micStart.addEventListener("click", startMicrophone);
micStop.addEventListener("click", stopMicrophone);
nearButton.addEventListener("click", () => beginTrial("near"));
farButton.addEventListener("click", () => beginTrial("far"));
resetButton.addEventListener("click", () => {
  trials.near.length = 0;
  trials.far.length = 0;
  renderResults();
  status.textContent = "측정값을 초기화했습니다.";
});
window.addEventListener("beforeunload", stopMicrophone);
renderResults();
