// Voice Cleaner page: pick files, choose how to clean, watch the queue, compare before/after.
const $ = s => document.querySelector(s);
const esc = s => String(s ?? "").replace(/[&<>"']/g, c => `&#${c.charCodeAt(0)};`);
const api = async (url, opt = {}) => {
  const r = await fetch(url, { headers: { "Content-Type": "application/json" }, ...opt });
  if (!r.ok) throw new Error((await r.json().catch(() => ({}))).detail || r.statusText);
  return r.json();
};
const tilde = p => p && CFG.home && p.startsWith(CFG.home) ? "~" + p.slice(CFG.home.length) : p;  // shorter paths on screen
const toast = msg => { const t = $("#toast"); t.textContent = msg; t.classList.add("show"); clearTimeout(t._h); t._h = setTimeout(() => t.classList.remove("show"), 3500); };

// Settings live in localStorage so the next batch starts where the last one left off.
const DEF = { content: "speech", tuning: "auto", mode: "standard", music: "keep", even: false, declick: false, fmt: "wav", manual: null };
const S = { ...DEF, ...JSON.parse(localStorage.getItem("vc") || "{}") };
const save = () => localStorage.setItem("vc", JSON.stringify(S));
let CFG, pending = [], jobs = [], selected = null;

const EXPLAIN = {
  "speech:auto": "Measures each file and picks the noise reduction, clarity and tone itself.",
  "mixed:auto": "Cleans the voice, keeps music and singing as they are, evens levels, removes camera clicks and softens harshness in songs.",
  Podcast: "Warm, even and clear, at podcast loudness (-16 LUFS).",
  YouTube: "Brighter and punchier, at YouTube loudness (-14 LUFS).",
  Voiceover: "Warm and tight with extra headroom, for mixing under music later (-18 LUFS).",
  custom: "Uses the sliders under Advanced.",
};

// ---- choosing --------------------------------------------------------------------------------------------------
function radios(el, value, onPick) {
  el.querySelectorAll("[role=radio]").forEach(b => {
    b.setAttribute("aria-checked", b.dataset.v === value);
    b.onclick = () => onPick(b.dataset.v);
  });
}

function render() {
  radios($("#content"), S.content, v => { S.content = v; S.even = S.declick = v === "mixed"; render(); });
  radios($("#tuning"), S.tuning, v => { S.tuning = v; if (v !== "custom") S.manual = null; render(); });
  radios($("#mode"), S.mode, v => { S.mode = v; render(); });
  radios($("#music"), S.music, v => { S.music = v; render(); });
  $("#music-field").hidden = S.content !== "mixed";
  $("#even").checked = S.even; $("#declick").checked = S.declick; $("#fmt").value = S.fmt;
  $("#explain").textContent = EXPLAIN[S.tuning === "auto" ? `${S.content}:auto` : S.tuning];
  const vals = S.manual || { ...CFG.base, ...(CFG.presets[S.tuning] || {}) };
  for (const c of CFG.controls) {
    $(`#c-${c[0]}`).value = vals[c[0]];
    $(`#o-${c[0]}`).textContent = vals[c[0]];
  }
  $("#c-channel").value = vals.channel; $("#c-normalize").checked = vals.normalize;
  document.querySelector(".group[data-g=Studio]").classList.toggle("off", S.mode !== "studio");
  const n = pending.length;
  $("#go").disabled = !n;
  $("#go").textContent = n ? `Clean ${n} file${n > 1 ? "s" : ""}` : "Add files to start";
  save();
}

function buildControls() {
  const groups = {};
  for (const [k, g, label, lo, hi, , step, hint] of CFG.controls) {
    groups[g] ??= `<div class="group" data-g="${g}"><h4>${g}</h4>`;
    groups[g] += `<div class="slider"><div class="top"><label for="c-${k}">${esc(label)}</label><output id="o-${k}"></output></div>
      <input type="range" id="c-${k}" data-k="${k}" min="${lo}" max="${hi}" step="${step}"><small>${esc(hint)}</small></div>`;
  }
  groups.Noise += `<div class="slider"><label class="lbl" for="c-channel">Stereo channels</label><select id="c-channel">
    ${CFG.channels.map(c => `<option>${c}</option>`).join("")}</select><small class="hint">Auto uses only the cleaner side when the two mics differ</small></div>`;
  groups.Volume += `<label class="toggle slider"><input type="checkbox" id="c-normalize"><span><b>Normalize loudness</b><small>To the loudness target</small></span></label>`;
  $("#controls").innerHTML = Object.values(groups).map(h => h + "</div>").join("");
  const custom = () => {  // first touch: start Custom from what was showing
    if (S.tuning !== "custom") { S.manual = { ...CFG.base, ...(CFG.presets[S.tuning] || {}) }; S.tuning = "custom"; }
  };
  $("#controls").addEventListener("input", e => {
    custom();
    const k = e.target.dataset.k || e.target.id.slice(2);
    S.manual[k] = e.target.type === "checkbox" ? e.target.checked : e.target.type === "range" ? +e.target.value : e.target.value;
    render();
  });
}

// ---- adding files -----------------------------------------------------------------------------------------------
function addPending(items) {
  const have = new Set(pending.map(p => p.path || p.file.name + p.file.size));
  for (const it of items) if (!have.has(it.path || it.file.name + it.file.size)) pending.push(it);
  drawPending(); render();
}
function drawPending() {
  $("#pending").hidden = !pending.length;
  $("#pending-count").textContent = `Ready to clean · ${pending.length}`;
  $("#pending-list").innerHTML = pending.map((p, i) => `<li><span>${esc(p.path ? p.path.split("/").pop() : p.file.name)}</span>
    <small>${p.path ? "on this computer" : "upload"}</small><button class="x" data-i="${i}" aria-label="Remove">×</button></li>`).join("");
}
$("#pending-list").onclick = e => { if (e.target.dataset.i) { pending.splice(+e.target.dataset.i, 1); drawPending(); render(); } };
$("#pending-clear").onclick = () => { pending = []; drawPending(); render(); };
$("#pick").onchange = e => { addPending([...e.target.files].map(file => ({ file }))); e.target.value = ""; };
const drop = $("#drop");
["dragenter", "dragover"].forEach(t => drop.addEventListener(t, e => { e.preventDefault(); drop.classList.add("over"); }));
["dragleave", "drop"].forEach(t => drop.addEventListener(t, () => drop.classList.remove("over")));
drop.addEventListener("drop", e => {
  e.preventDefault();
  const files = [...e.dataTransfer.files].filter(f => /^(audio|video)\//.test(f.type));
  if (!files.length) return toast("Only audio and video files can be cleaned. For a folder, type its path below.");
  addPending(files.map(file => ({ file })));
});
$("#path-form").onsubmit = async e => {
  e.preventDefault();
  let path = $("#path").value.trim(); const hint = $("#path-hint");
  try {
    if (!path) path = (await api("/api/pick", { method: "POST" })).path;  // empty field: the Mac's folder dialog
    if (!path) return;
    const { files, folder } = await api("/api/scan", { method: "POST", body: JSON.stringify({ path }) });
    if (!files.length) throw new Error("No audio or video files in that folder");
    addPending(files.map(path => ({ path, folder })));
    $("#path").value = ""; hint.classList.remove("bad");
    hint.textContent = `Added ${files.length} file${files.length > 1 ? "s" : ""}. ${folder ? "Cleaned copies go in its Enhanced folder." : "The cleaned copy is saved next to it."}`;
  } catch (err) { hint.textContent = err.message; hint.classList.add("bad"); }
};

$("#go").onclick = async () => {
  const go = $("#go"), batch = pending; go.disabled = true;
  try {
    const uploads = [];
    for (const [i, p] of batch.filter(p => p.file).entries()) {
      go.textContent = `Uploading ${i + 1} of ${batch.filter(p => p.file).length}…`;
      const fd = new FormData(); fd.append("file", p.file);
      const r = await fetch("/api/upload", { method: "POST", body: fd });
      if (!r.ok) throw new Error(`Upload failed: ${p.file.name}`);
      uploads.push((await r.json()).path);
    }
    const settings = { ...S, manual: S.tuning === "custom" ? S.manual : null };
    const added = await api("/api/jobs", { method: "POST", body: JSON.stringify(
      { settings, paths: batch.filter(p => p.path).map(({ path, folder }) => ({ path, folder })), uploads }) });
    if (!added.length) throw new Error("Nothing was added. Try adding the files again.");
    pending = []; drawPending();
    selected ??= added[0]?.id;
    toast(`${added.length} file${added.length > 1 ? "s" : ""} added to the queue`);
    poll();
  } catch (err) { toast(err.message); }
  render();
};

["even", "declick"].forEach(k => $(`#${k}`).onchange = e => { S[k] = e.target.checked; render(); });
$("#fmt").onchange = e => { S.fmt = e.target.value; render(); };

// ---- queue ------------------------------------------------------------------------------------------------------
const LABEL = { queued: "Waiting", working: "Working", done: "Done", failed: "Failed" };
function drawJobs() {
  const counts = jobs.reduce((c, j) => (c[j.status] = (c[j.status] || 0) + 1, c), {});
  $("#empty").hidden = !!jobs.length;
  $("#queue-count").textContent = jobs.length ? [counts.working && "1 working", counts.queued && `${counts.queued} waiting`,
    counts.done && `${counts.done} done`, counts.failed && `${counts.failed} failed`].filter(Boolean).join(" · ") : "";
  $("#clear-done").hidden = !(counts.done || counts.failed);
  $("#jobs").innerHTML = jobs.map(j => `<li class="job ${j.id === selected ? "sel" : ""}" data-id="${j.id}" tabindex="0">
    <span class="name">${esc(j.name)}</span>
    <span class="state">${j.status === "working" ? `${Math.round(j.progress * 100)}%` : ""}<span class="badge ${j.status}">${LABEL[j.status]}</span>
      ${j.status !== "working" ? `<button class="x" data-del="${j.id}" aria-label="Remove from list">×</button>` : ""}</span>
    <span class="sub">${esc(j.status === "working" ? j.stage : j.status === "failed" ? j.error : j.status === "done" ? `Saved ${j.output.split("/").pop()}` : tilde(j.folder) || "Uploaded")}</span>
    ${j.status === "working" ? `<div class="bar-track"><div class="bar-fill" style="width:${j.progress * 100}%"></div></div>` : ""}</li>`).join("");
  drawDetail();
}
$("#jobs").onclick = async e => {
  const del = e.target.dataset.del;
  if (del) {
    await api(`/api/jobs/${del}`, { method: "DELETE" }).catch(err => toast(err.message));
    if (selected === del) selected = null;
    return poll();
  }
  const li = e.target.closest(".job"); if (li) { selected = li.dataset.id; drawJobs(); }
};
$("#jobs").onkeydown = e => { if (e.key === "Enter" && e.target.classList.contains("job")) e.target.click(); };
$("#clear-done").onclick = async () => {
  for (const j of jobs.filter(j => j.status === "done" || j.status === "failed")) await api(`/api/jobs/${j.id}`, { method: "DELETE" });
  selected = null; poll();
};

let timer;
async function poll() {
  clearTimeout(timer);
  try { jobs = await api("/api/jobs"); drawJobs(); } catch { /* server restarting; try again */ }
  timer = setTimeout(poll, jobs.some(j => j.status === "queued" || j.status === "working") ? 1000 : 5000);
}

// ---- detail: before/after on one player, so switching keeps the position ------------------------------------------
const audio = $("#audio");
let side = "after", shown = null;
const fmtT = s => isFinite(s) ? `${Math.floor(s / 60)}:${String(Math.floor(s % 60)).padStart(2, "0")}` : "0:00";
function drawDetail() {
  const j = jobs.find(j => j.id === selected);
  $("#detail").hidden = !j;
  if (!j) { if (shown) { audio.pause(); audio.removeAttribute("src"); shown = null; } return; }
  $("#d-name").textContent = j.name;
  $("#d-where").textContent = j.folder ? `From ${tilde(j.folder)}` : "Uploaded";
  $("#player").classList.toggle("off", !j.preview);
  $("#d-notes").innerHTML = j.notes.map(n => `<li>${esc(n)}</li>`).join("");
  $("#d-saved").innerHTML = j.status === "failed" ? `<div class="err">${esc(j.error)}</div>`
    : j.status !== "done" ? `<span class="hint">${j.status === "working" ? esc(j.stage) : "Waiting its turn"}</span>`
    : j.folder ? `Saved as <code>${esc(tilde(j.output))}</code><button class="link" id="copy">Copy path</button>`
    : `<a href="/api/jobs/${j.id}/download" download>Download ${esc(j.output.split("/").pop())}</a>`;
  if ($("#copy")) $("#copy").onclick = () => navigator.clipboard.writeText(j.output).then(() => toast("Path copied"));
  radios(document.querySelector(".ab"), side, setSide);
  if (j.preview && shown !== j.id) { shown = j.id; load(); }
}
function load(keep = 0, play = false) {
  audio.src = `/api/jobs/${shown}/${side}`;
  audio.onloadedmetadata = () => { audio.currentTime = Math.min(keep, audio.duration || 0); if (play) audio.play(); };
}
function setSide(v) {
  if (v === side) return;
  side = v; radios(document.querySelector(".ab"), side, setSide);
  if (shown) load(audio.currentTime, !audio.paused);
}
$("#play").onclick = () => audio.paused ? audio.play() : audio.pause();
audio.onplay = audio.onpause = () => $("#play-icon").setAttribute("d", audio.paused ? "M8 5v14l11-7z" : "M7 5h4v14H7zM13 5h4v14h-4z");
audio.ontimeupdate = () => {
  $("#t-now").textContent = fmtT(audio.currentTime); $("#t-len").textContent = fmtT(audio.duration);
  if (!seeking) $("#seek").value = audio.duration ? audio.currentTime / audio.duration * 1000 : 0;
};
let seeking = false;
$("#seek").oninput = () => { seeking = true; $("#t-now").textContent = fmtT($("#seek").value / 1000 * audio.duration); };
$("#seek").onchange = () => { audio.currentTime = $("#seek").value / 1000 * audio.duration; seeking = false; };
document.addEventListener("keydown", e => {  // space plays/pauses, B/A switch sides, unless typing
  if (e.target.matches("input, select, textarea") || $("#detail").hidden) return;
  if (e.key === " ") { e.preventDefault(); $("#play").click(); }
  if (e.key === "b" || e.key === "a") setSide(e.key === "b" ? "before" : "after");
});

// ---- guide ------------------------------------------------------------------------------------------------------
$("#guide-open").onclick = async () => {
  $("#guide").showModal();
  if (!$("#guide-body").dataset.ok) { $("#guide-body").innerHTML = await (await fetch("/api/guide")).text(); $("#guide-body").dataset.ok = 1; }
};
$("#guide-close").onclick = () => $("#guide").close();
$("#guide").onclick = e => { if (e.target.id === "guide") $("#guide").close(); };

// ---- start ------------------------------------------------------------------------------------------------------
(async () => {
  CFG = await api("/api/config");
  $("#tuning").innerHTML = ["auto", ...Object.keys(CFG.presets), "custom"].map(t =>
    `<button type="button" role="radio" data-v="${t}">${t === "auto" ? "Auto" : t === "custom" ? "Custom" : t}</button>`).join("");
  buildControls(); render(); poll();
  navigator.serviceWorker?.register("/sw.js");
})();
