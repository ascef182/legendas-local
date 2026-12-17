// A tela "Assistir": vídeo com legenda, lista de falas e a onda do áudio com as palavras por cima.
import { findCueIndex } from "./cues.js";
import { peakColumns, timeAtX, zoomWindow } from "./waveform.js";

const ZOOM_SPAN_S = 180;
const COLORS = { paper: "#ffffff", wave: "#777777", words: "#000000", flag: "#ffe600", playhead: "#000000" };

const root = document.querySelector(".watch");
if (root) start(root);

async function getJson(url) {
  const response = await fetch(url, { cache: "no-store" });
  if (!response.ok) throw new Error(url + " respondeu " + response.status);
  return response.json();
}

function clock(seconds) {
  const total = Math.max(0, Math.floor(seconds));
  const h = Math.floor(total / 3600);
  const m = Math.floor((total % 3600) / 60);
  const s = total % 60;
  const pad = (n) => String(n).padStart(2, "0");
  return h ? `${h}:${pad(m)}:${pad(s)}` : `${pad(m)}:${pad(s)}`;
}

function start(root) {
  const job = root.dataset.job;
  const video = document.getElementById("video");
  const list = document.getElementById("cue-list");
  const buttons = [...document.querySelectorAll("[data-track-button]")];
  let cues = [];
  let current = -1;

  function renderCues() {
    list.textContent = "";
    cues.forEach((cue, index) => {
      const row = document.createElement("button");
      row.type = "button";
      row.className = "cue";
      const time = document.createElement("b");
      time.textContent = clock(cue.start);
      const text = document.createElement("span");
      text.textContent = cue.text.replace("\n", " ");
      row.append(time, text);
      row.addEventListener("click", () => {
        video.currentTime = cue.start + 0.01;
      });
      list.appendChild(row);
    });
    current = -1;
  }

  function highlight() {
    const index = findCueIndex(cues, video.currentTime);
    if (index === current) return;
    if (current >= 0 && list.children[current]) list.children[current].classList.remove("now");
    current = index;
    if (index >= 0 && list.children[index]) {
      const row = list.children[index];
      row.classList.add("now");
      list.scrollTop = row.offsetTop - list.clientHeight / 2;
    }
  }

  async function selectTrack(id) {
    for (const element of video.querySelectorAll("track")) {
      element.track.mode = element.dataset.track === id ? "showing" : "disabled";
    }
    buttons.forEach((button) => button.classList.toggle("on", button.dataset.trackButton === id));
    try {
      cues = await getJson(`/api/jobs/${job}/cues/${id}.json`);
    } catch (error) {
      cues = [];
    }
    renderCues();
    highlight();
  }

  buttons.forEach((button) => button.addEventListener("click", () => selectTrack(button.dataset.trackButton)));
  if (buttons.length) selectTrack(buttons[0].dataset.trackButton);

  // ---- a onda do áudio ----
  const overview = document.getElementById("wave-all");
  const zoom = document.getElementById("wave-zoom");
  if (overview && zoom) setupWave(job, video, overview, zoom);

  video.addEventListener("timeupdate", highlight);
  video.addEventListener("seeked", highlight);
}

async function setupWave(job, video, overview, zoom) {
  let wave;
  let words = { words: [], flags: [] };
  try {
    [wave, words] = await Promise.all([
      getJson(`/api/jobs/${job}/waveform.json`),
      getJson(`/api/jobs/${job}/words.json`).catch(() => words),
    ]);
  } catch (error) {
    overview.replaceWith(Object.assign(document.createElement("p"), { textContent: "Não consegui calcular a onda do áudio." }));
    zoom.remove();
    return;
  }
  const duration = wave.peaks.length * wave.step_s;

  function fit(canvas) {
    const ratio = window.devicePixelRatio || 1;
    const width = Math.max(1, Math.round(canvas.clientWidth * ratio));
    const height = Math.max(1, Math.round(canvas.clientHeight * ratio));
    if (canvas.width !== width) canvas.width = width;
    if (canvas.height !== height) canvas.height = height;
    return { width, height, ratio };
  }

  function drawStrip(canvas, startS, endS) {
    const { width, height, ratio } = fit(canvas);
    const ctx = canvas.getContext("2d");
    const span = endS - startS;
    const xOf = (t) => ((t - startS) / span) * width;
    ctx.fillStyle = COLORS.paper;
    ctx.fillRect(0, 0, width, height);

    ctx.fillStyle = COLORS.flag; // trechos marcados para revisão
    for (const flag of words.flags) {
      if (flag.end < startS || flag.start > endS) continue;
      ctx.fillRect(xOf(flag.start), 0, Math.max(xOf(flag.end) - xOf(flag.start), 2 * ratio), height);
    }

    const columns = peakColumns(wave.peaks, wave.step_s, startS, endS, width);
    const strip = 10 * ratio; // faixa das palavras, embaixo
    const middle = (height - strip) / 2;
    ctx.fillStyle = COLORS.wave;
    for (let x = 0; x < width; x++) {
      const bar = Math.max(columns[x] * (height - strip) * 0.95, columns[x] > 0 ? ratio : 0);
      ctx.fillRect(x, middle - bar / 2, 1, bar);
    }

    ctx.fillStyle = COLORS.words; // uma barra por palavra transcrita
    for (const word of words.words) {
      if (word.e < startS || word.s > endS) continue;
      ctx.fillRect(xOf(word.s), height - strip, Math.max(xOf(word.e) - xOf(word.s), 1), strip);
    }

    const at = video.currentTime;
    if (at >= startS && at <= endS) {
      ctx.fillStyle = COLORS.playhead;
      ctx.fillRect(xOf(at) - ratio, 0, 2 * ratio, height);
    }
  }

  function draw() {
    drawStrip(overview, 0, duration);
    const window_ = zoomWindow(video.currentTime || 0, ZOOM_SPAN_S, duration);
    drawStrip(zoom, window_.start, window_.end);
  }

  function seekFrom(canvas, startOf, endOf) {
    canvas.addEventListener("click", (event) => {
      const rect = canvas.getBoundingClientRect();
      const [start, end] = [startOf(), endOf()];
      video.currentTime = Math.min(Math.max(timeAtX(event.clientX - rect.left, rect.width, start, end), 0), duration);
    });
  }
  seekFrom(overview, () => 0, () => duration);
  seekFrom(zoom, () => zoomWindow(video.currentTime || 0, ZOOM_SPAN_S, duration).start, () => zoomWindow(video.currentTime || 0, ZOOM_SPAN_S, duration).end);

  let drawn = -1;
  function frame() {
    if (Math.abs(video.currentTime - drawn) > 0.05) {
      drawn = video.currentTime;
      draw();
    }
    requestAnimationFrame(frame);
  }
  window.addEventListener("resize", () => {
    drawn = -1;
  });
  draw();
  requestAnimationFrame(frame);
}
