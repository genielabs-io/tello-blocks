"use strict";

const $ = (id) => document.getElementById(id);
const storageKey = "tello-blocks-project-v1";
const maxBlocks = 96;
const stack = $("stack");
const board = document.querySelector(".board");
const dialog = $("confirm-flight");
const canvas = $("map");
const ctx = canvas.getContext("2d");
const example = () => [
  { op: "takeoff" }, { op: "forward", value: 30 },
  { op: "cw", value: 90 }, { op: "wait", value: 2 }, { op: "land" },
];
const square = () => [
  { op: "takeoff" }, { op: "repeat", value: 4,
    body: [{ op: "forward", value: 50 }, { op: "cw", value: 90 }] },
  { op: "land" },
];
let spec;
let definitions;
let blocks = example();
let group = "move";
let insertion = [];
let drag = null;
let mode = null;
let mission = null;
let token = null;
let uncertain = false;
let canEmergency = false;
let operationPending = false;
let active = [];
let trace = null;
let logCount = 0;
let pollGeneration = 0;
let lastCameraFetch = 0;

function parseProject(project) {
  if (!project || ![1, 2].includes(project.version)) {
    throw new Error("Tello Blocks 프로젝트 형식을 확인하세요.");
  }
  let count = 0;
  function rows(items, depth) {
    if (!Array.isArray(items) || depth > 7) throw new Error("블록의 중첩 구조를 확인하세요.");
    return items.map((block) => {
      if (++count > maxBlocks) throw new Error("블록을 최대 96개까지 가져올 수 있습니다.");
      if (!block || !Object.hasOwn(definitions, block.op)) throw new Error("알 수 없는 블록이 있습니다.");
      const def = definitions[block.op];
      const copy = { op: block.op };
      if (def.value) copy.value = Number.isFinite(block.value) ? block.value : null;
      if (def.fields) {
        copy.fields = {};
        for (const [key, field] of Object.entries(def.fields)) {
          const value = block.fields?.[key];
          copy.fields[key] = field.number
            ? (Number.isFinite(value) ? value : null)
            : (typeof value === "string" ? value.slice(0, 200) : defaultField(field));
        }
      }
      for (const key of Object.keys(def.children ?? {})) copy[key] = rows(block[key], depth + 1);
      return copy;
    });
  }
  return rows(project.blocks, 0);
}

function project() {
  return { version: 2, blocks };
}

function save() {
  try {
    localStorage.setItem(storageKey, JSON.stringify(project()));
    $("project-state").textContent = "이 브라우저에 자동 저장됨";
  } catch {
    $("project-state").textContent = "자동 저장 불가 · 내보내기로 저장";
  }
}

function status(message, error = false) {
  $("status").textContent = message;
  $("status").classList.toggle("error", error);
}

function connection(battery) {
  const label = $("connection-state");
  label.textContent = battery === null ? "기체 미확인" : "Tello 연결 · 배터리 " + battery + "%";
  label.classList.toggle("connected", battery !== null);
}

function action(label, title, callback) {
  const button = document.createElement("button");
  button.type = "button";
  button.textContent = label;
  button.title = title;
  button.setAttribute("aria-label", title);
  button.addEventListener("click", callback);
  return button;
}

function samePath(a, b) {
  return a.length === b.length && a.every((part, i) => part === b[i]);
}

function atPath(path) {
  return path.reduce((node, part) => node[part], blocks);
}

function blockCount(list) {
  return list.reduce((count, block) => count + 1 +
    Object.keys(definitions[block.op].children ?? {}).reduce((n, key) => n + blockCount(block[key]), 0), 0);
}

function optionsFor(field) {
  return field.sensor ? spec.sensors : field.choices;
}

function defaultField(field) {
  const options = optionsFor(field);
  if (options) return Object.keys(options)[0];
  return field.number ? field.number[2] : field.name ?? field.text;
}

function newBlock(op) {
  const def = definitions[op];
  const block = { op };
  if (def.value) block.value = def.value[2];
  if (def.fields) {
    block.fields = Object.fromEntries(Object.entries(def.fields).map(([key, field]) => [key, defaultField(field)]));
  }
  for (const key of Object.keys(def.children ?? {})) block[key] = [];
  return block;
}

function addBlock(op, target = insertion, index) {
  if (mode || blockCount(blocks) >= maxBlocks) return;
  if (op === "takeoff" || op === "land") {
    target = [];
    index = op === "takeoff" ? 0 : blocks.length;
  }
  if (op === "define") {
    target = [];
    index = blocks.at(-1)?.op === "land" ? blocks.length - 1 : blocks.length;
  }
  const rows = atPath(target);
  const position = index ?? (target.length === 0 && rows.at(-1)?.op === "land" ? rows.length - 1 : rows.length);
  rows.splice(position, 0, newBlock(op));
  insertion = target;
  update();
}

function moveBlock(source, target, position) {
  if (mode || samePath(source, target.slice(0, source.length))) return;
  const parent = source.slice(0, -1);
  const from = atPath(parent);
  const to = atPath(target);
  const index = source.at(-1);
  if (from === to && position > index) position -= 1;
  const [block] = from.splice(index, 1);
  to.splice(position, 0, block);
  // A splice can shift nested indices. Reset the click target to the root.
  insertion = [];
  update();
  toFocus(to, position);
}

function toFocus(rows, index) {
  const row = [...document.querySelectorAll("#stack .block-row")].find((node) =>
    atPath(JSON.parse(node.dataset.path)) === rows[index]);
  row?.querySelector(".step-controls button:not(:disabled)")?.focus();
}

function beginDrag(event, data) {
  if (mode) {
    event.preventDefault();
    return;
  }
  drag = data;
  event.dataTransfer.setData("text/plain", "tello-block");
  event.dataTransfer.effectAllowed = data.op ? "copy" : "move";
}

function endDrag() {
  drag = null;
  board.querySelectorAll(".drop-target").forEach((node) => node.classList.remove("drop-target"));
}

function renderPalette() {
  const categories = $("categories");
  categories.replaceChildren();
  for (const [id, label] of Object.entries(spec.groups)) {
    const button = action(label, label + " 블록 보기", () => {
      group = id;
      renderPalette();
      categories.querySelector('[aria-pressed="true"]').focus();
    });
    button.setAttribute("aria-pressed", String(group === id));
    categories.append(button);
  }
  const palette = $("palette");
  palette.replaceChildren();
  const heading = document.createElement("h3");
  heading.textContent = spec.groups[group];
  palette.append(heading);
  for (const [op, def] of Object.entries(definitions)) {
    if (def.group !== group) continue;
    const button = action("+ " + def.label, def.label + " 블록 추가", () => addBlock(op));
    button.className = "block " + def.group;
    button.draggable = true;
    button.addEventListener("dragstart", (event) => beginDrag(event, { op }));
    button.addEventListener("dragend", endDrag);
    palette.append(button);
  }
  renderControls();
}

function fieldControl(field, value, change) {
  const label = document.createElement("label");
  label.textContent = field.label;
  const options = optionsFor(field);
  const input = document.createElement(options ? "select" : "input");
  if (options) {
    for (const [key, name] of Object.entries(options)) input.append(new Option(name, key));
  } else if (field.number) {
    input.type = "number";
    [input.min, input.max] = field.number;
    input.step = 1;
  } else {
    input.type = "text";
    input.maxLength = field.name !== undefined ? 24 : 200;
  }
  input.value = value ?? "";
  input.disabled = Boolean(mode);
  input.addEventListener("input", () => {
    change(field.number ? (Number.isFinite(input.valueAsNumber) ? input.valueAsNumber : null) : input.value);
    save();
    trace = null;
    drawMap();
  });
  label.append(input);
  return label;
}

function renderList(list, prefix) {
  list.dataset.list = JSON.stringify(prefix);
  list.classList.add("block-list");
  for (const [index, block] of atPath(prefix).entries()) {
    const def = definitions[block.op];
    const path = [...prefix, index];
    const item = document.createElement("li");
    const row = document.createElement("div");
    row.className = "block-row block " + def.group;
    row.dataset.path = JSON.stringify(path);
    const grip = document.createElement("span");
    grip.className = "grip";
    grip.textContent = "⠿";
    grip.draggable = !mode;
    grip.setAttribute("aria-hidden", "true");
    grip.addEventListener("dragstart", (event) => beginDrag(event, { path }));
    grip.addEventListener("dragend", endDrag);
    const label = document.createElement("span");
    label.className = "block-name";
    label.textContent = def.label;
    row.append(grip, label);

    if (def.value) {
      row.append(fieldControl({ label: def.value[3], number: def.value }, block.value, (value) => {
        block.value = value;
      }));
    }
    const controls = document.createElement("div");
    controls.className = "step-controls";
    const earlier = action("↑", def.label + " 위로", () => moveBlock(path, prefix, index - 1));
    const later = action("↓", def.label + " 아래로", () => moveBlock(path, prefix, index + 2));
    const remove = action("×", def.label + " 삭제", () => {
      atPath(prefix).splice(index, 1);
      insertion = [];
      update();
    });
    earlier.disabled = Boolean(mode) || index === 0;
    later.disabled = Boolean(mode) || index === atPath(prefix).length - 1;
    remove.disabled = Boolean(mode);
    controls.append(earlier, later, remove);
    row.append(controls);
    if (def.fields) {
      const fields = document.createElement("div");
      fields.className = "block-fields";
      for (const [key, field] of Object.entries(def.fields)) {
        fields.append(fieldControl(field, block.fields[key], (value) => { block.fields[key] = value; }));
      }
      row.append(fields);
    }
    item.append(row);
    for (const [key, name] of Object.entries(def.children ?? {})) {
      const childPath = [...path, key];
      const section = document.createElement("section");
      section.className = "block-branch";
      const target = action(name + "에 추가", name + " 영역 선택", () => {
        insertion = childPath;
        renderBlocks();
        $("palette").querySelector("button")?.focus();
      });
      target.setAttribute("aria-pressed", String(samePath(insertion, childPath)));
      target.disabled = Boolean(mode);
      const children = document.createElement("ol");
      renderList(children, childPath);
      section.append(target, children);
      item.append(section);
    }
    list.append(item);
  }
}

function renderBlocks() {
  stack.replaceChildren();
  renderList(stack, []);
  $("root-target").setAttribute("aria-pressed", String(!insertion.length));
  $("empty").hidden = blocks.length > 0;
  highlight(active);
}

function update() {
  trace = null;
  renderControls();
  save();
  renderBlocks();
  drawMap();
}

function dropLocation(target) {
  const row = target.closest(".block-row");
  if (row) {
    const path = JSON.parse(row.dataset.path);
    return { node: row, prefix: path.slice(0, -1), index: path.at(-1) };
  }
  const list = target.closest("[data-list]") ?? stack;
  const prefix = JSON.parse(list.dataset.list);
  const rows = atPath(prefix);
  const index = !prefix.length && drag?.op !== "land" && rows.at(-1)?.op === "land" ? rows.length - 1 : rows.length;
  return { node: list, prefix, index };
}

board.addEventListener("dragover", (event) => {
  if (!drag || mode) return;
  event.preventDefault();
  event.dataTransfer.dropEffect = drag.op ? "copy" : "move";
  board.querySelector(".drop-target")?.classList.remove("drop-target");
  dropLocation(event.target).node.classList.add("drop-target");
});
board.addEventListener("drop", (event) => {
  if (!drag || mode) return;
  event.preventDefault();
  const { prefix, index } = dropLocation(event.target);
  const { op, path } = drag;
  endDrag();
  if (op) addBlock(op, prefix, index);
  else moveBlock(path, prefix, index);
});

function highlight(path) {
  active = path;
  for (const row of stack.querySelectorAll(".block-row")) {
    row.classList.toggle("active", path.length > 0 && samePath(JSON.parse(row.dataset.path), path));
  }
}

function plannedBlocks() {
  const list = [];
  let remaining = 240;
  const functions = Object.fromEntries(blocks.filter((block) => block.op === "define")
    .map((block) => [block.fields.name, block.body]));
  function append(rows, depth) {
    if (depth > 7) return;
    for (const block of rows) {
      if (--remaining < 0) return;
      if (["if", "while", "break"].includes(block.op)) return;
      if (block.op === "repeat") {
        for (let i = 0; i < Math.min(20, block.value ?? 0) && remaining > 0; i++) append(block.body, depth + 1);
      } else if (block.op === "call" && Object.hasOwn(functions, block.fields.name)) {
        append(functions[block.fields.name], depth + 1);
      } else {
        list.push(block);
      }
    }
  }
  append(blocks, 0);
  return list;
}

function pathPoints(rows) {
  let x = 0, y = 0, heading = 0, z = 0;
  const points = [{ x, y, heading, z }];
  for (const block of rows) {
    const { op, fields = {} } = block;
    const value = block.value ?? 0;
    const offset = { forward: 0, right: 90, back: 180, left: 270 }[op];
    const mapPosition = (front, left) => {
      const angle = heading * Math.PI / 180;
      return { x: x + Math.sin(angle) * front - Math.cos(angle) * left,
        y: y - Math.cos(angle) * front - Math.sin(angle) * left };
    };
    if (offset !== undefined) {
      const radians = (heading + offset) * Math.PI / 180;
      x += Math.sin(radians) * value;
      y -= Math.cos(radians) * value;
    }
    if (op === "go" || op === "curve") {
      const end = op === "go" ? "" : "2";
      const target = mapPosition(fields["x" + end] ?? 0, fields["y" + end] ?? 0);
      if (op === "curve") {
        const mid = mapPosition(fields.x1 ?? 0, fields.y1 ?? 0);
        for (let i = 1; i < 16; i++) {
          const t = i / 16;
          const a = (1 - t) * (1 - 2 * t), b = 4 * t * (1 - t), c = t * (2 * t - 1);
          points.push({ x: a * x + b * mid.x + c * target.x, y: a * y + b * mid.y + c * target.y, heading, z });
        }
      }
      ({ x, y } = target);
      z += fields["z" + end] ?? 0;
    }
    if (op === "cw") heading += value;
    if (op === "ccw") heading -= value;
    if (op === "up") z += value;
    if (op === "down") z -= value;
    if (op === "takeoff" || op === "land") z = 0;
    points.push({ x, y, heading, z });
  }
  return points;
}

function drawMap() {
  const width = canvas.width, height = canvas.height;
  ctx.clearRect(0, 0, width, height);
  ctx.fillStyle = "#cbd7e6";
  for (let x = 16; x < width; x += 24) {
    for (let y = 16; y < height; y += 24) ctx.fillRect(x, y, 2, 2);
  }
  if (!definitions) return;
  const planned = pathPoints(plannedBlocks());
  const walked = pathPoints(trace ?? []);
  const points = [...planned, ...walked];
  const xs = points.map((p) => p.x), ys = points.map((p) => p.y);
  const left = Math.min(-60, ...xs), right = Math.max(60, ...xs);
  const top = Math.min(-45, ...ys), bottom = Math.max(45, ...ys);
  const scale = Math.min((width - 100) / (right - left), (height - 98) / (bottom - top));
  const px = (p) => width / 2 + (p.x - (left + right) / 2) * scale;
  const py = (p) => height / 2 + (p.y - (top + bottom) / 2) * scale;
  function drawPath(path, color, dash) {
    ctx.beginPath();
    ctx.moveTo(px(path[0]), py(path[0]));
    for (const point of path.slice(1)) ctx.lineTo(px(point), py(point));
    ctx.strokeStyle = color;
    ctx.lineWidth = 5;
    ctx.setLineDash(dash);
    ctx.stroke();
    ctx.setLineDash([]);
  }
  drawPath(planned, "#6991cc", [8, 8]);
  if (trace) drawPath(walked, "#154fcb", []);
  ctx.fillStyle = "#192234";
  ctx.beginPath();
  ctx.arc(px(planned[0]), py(planned[0]), 6, 0, 2 * Math.PI);
  ctx.fill();
  const marker = walked.at(-1);
  ctx.save();
  ctx.translate(px(marker), py(marker));
  ctx.rotate(marker.heading * Math.PI / 180);
  ctx.fillStyle = "#154fcb";
  ctx.strokeStyle = "white";
  ctx.lineWidth = 3;
  ctx.beginPath();
  ctx.moveTo(0, -16);
  ctx.lineTo(11, 12);
  ctx.lineTo(0, 7);
  ctx.lineTo(-11, 12);
  ctx.closePath();
  ctx.fill();
  ctx.stroke();
  ctx.restore();
  $("altitude").textContent = trace?.length ? "계획상 높이 변화 " + marker.z + "cm" : "";
}

function renderControls() {
  const busy = Boolean(mode) || operationPending;
  const full = definitions && blockCount(blocks) >= maxBlocks;
  document.querySelectorAll("#palette button").forEach((button) => { button.disabled = Boolean(mode) || full; });
  for (const id of ["example", "square", "import", "export", "clear", "root-target"]) {
    $(id).disabled = Boolean(mode) || !definitions;
  }
  $("simulate").disabled = busy || !token || !definitions;
  $("fly").disabled = busy || !token || !definitions || uncertain;
  $("probe").disabled = busy || !token;
  $("probe-detail").disabled = busy || !token;
  $("wifi").disabled = busy || !token || uncertain;
  $("about").disabled = busy || uncertain;
  $("quit").disabled = busy || !token || uncertain;
  $("stop").disabled = !mode && !uncertain;
  $("emergency").hidden = !canEmergency;
}

function setMode(next) {
  if (mode === next) return;
  mode = next;
  renderControls();
  if (definitions) renderBlocks();
}

async function api(path, body, timeout = 13000) {
  const response = await fetch("/api/" + path, {
    method: "POST",
    headers: { "Content-Type": "application/json", "X-Tello-Token": token },
    body: JSON.stringify(body),
    signal: AbortSignal.timeout(timeout),
  });
  const result = await response.json();
  if (!response.ok) throw new Error(result.error);
  return result;
}

function showMedia(state) {
  const camera = $("camera");
  camera.hidden = !state.camera;
  if (state.camera && Date.now() - lastCameraFetch >= 600) {
    lastCameraFetch = Date.now();
    camera.src = "/camera.jpg?t=" + lastCameraFetch;
  }
  const gallery = $("captures");
  const names = state.captures ?? [];
  if (gallery.dataset.names === JSON.stringify(names)) return;
  gallery.dataset.names = JSON.stringify(names);
  gallery.replaceChildren();
  gallery.hidden = !names.length;
  for (const name of [...names].reverse()) {
    const link = document.createElement("a");
    link.href = "/captures/" + encodeURIComponent(name);
    link.textContent = (name.endsWith(".jpg") ? "사진" : "영상") + " · " + name.slice(15, 21);
    link.download = name;
    gallery.append(link);
  }
}

function applyState(state) {
  uncertain = state.status === "uncertain";
  canEmergency = state.can_emergency;
  if (!operationPending) connection(state.battery);
  showMedia(state);
  const running = ["running", "stopping"].includes(state.status);
  setMode(running ? (state.simulation ? "simulation" : "flight") : null);
  const own = Boolean(mission && mission === state.mission);
  if (own) {
    highlight(state.active ?? []);
    trace = state.trace;
    drawMap();
  }
  if (state.log.length < logCount) logCount = 0;
  if (logCount === 0) $("log").replaceChildren();
  for (const { message, time } of state.log.slice(logCount)) {
    const row = document.createElement("li");
    const clock = document.createElement("time");
    clock.textContent = time;
    row.append(clock, message);
    $("log").append(row);
    $("log").scrollTop = $("log").scrollHeight;
  }
  logCount = state.log.length;
  if (!running) mission = null;
  const messages = {
    running: state.simulation ? "모의 실행 중" : "실기체 실행 중",
    stopping: "착륙 요청 중",
    complete: state.simulation ? "모의 실행 완료" : "비행 프로그램 완료",
    stopped: "실행 중단",
    error: "실행 실패 · 로그를 확인하세요.",
    uncertain: "착륙 응답 미확인 · 기체를 직접 확인하세요.",
  };
  if (messages[state.status]) status(messages[state.status], state.status === "error" || uncertain);
  renderControls();
}

async function poll(generation = pollGeneration) {
  try {
    const state = await api("state", { mission });
    if (generation !== pollGeneration) return;
    applyState(state);
  } catch {
    if (generation !== pollGeneration) return;
    status("로컬 서버 응답 없음", true);
  }
  if (mode) setTimeout(() => poll(generation), 350);
}

async function run(simulation) {
  if (mode || !token || operationPending || (!simulation && uncertain)) return;
  const generation = ++pollGeneration;
  mission = crypto.randomUUID();
  trace = [];
  logCount = 0;
  $("log").replaceChildren();
  setMode(simulation ? "simulation" : "flight");
  status(simulation ? "프로그램 확인 중" : "기체와 연결하는 중");
  try {
    const state = await api(simulation ? "simulate" : "start", { mission, blocks });
    applyState(state);
    if (mode) await poll(generation);
  } catch (error) {
    await poll(generation);
    if (!mode) status(error.message, true);
  }
}

async function checkConnection(recheck) {
  operationPending = true;
  renderControls();
  connection(null);
  status(recheck ? "상세 검사 중 · 첫 응답 20초 뒤 같은 연결에서 다시 조회합니다."
    : "Tello 연결 확인 중");
  try {
    const result = await api("probe", { recheck }, recheck ? 38000 : 15000);
    connection(result.battery);
    if (recheck) {
      const first = "첫 배터리 " + result.first_battery + "%";
      status(result.recheck_error ? first + " · 재조회 실패: " + result.recheck_error
        : first + " · 20초 뒤 재조회 " + result.battery + "%", Boolean(result.recheck_error));
    } else {
      status("연결 확인 완료 · 배터리 " + result.battery + "%");
    }
  } catch (error) {
    status(error.message, true);
  } finally {
    operationPending = false;
    renderControls();
  }
}
$("probe").addEventListener("click", () => checkConnection(false));
$("probe-detail").addEventListener("click", () => checkConnection(true));
$("quit").addEventListener("click", async () => {
  try {
    await api("quit", {});
    token = null;
    renderControls();
    status("Tello Blocks가 종료됐습니다. 시작 메뉴에서 다시 열 수 있습니다.");
  } catch (error) {
    status(error.message, true);
  }
});
$("simulate").addEventListener("click", () => run(true));
$("fly").addEventListener("click", () => {
  $("mission-summary").textContent = "블록 " + blockCount(blocks) + "개 · 시작하면 기체가 실제로 움직입니다.";
  dialog.returnValue = "cancel";
  dialog.showModal();
});
dialog.addEventListener("close", () => {
  if (dialog.returnValue === "fly") run(false);
});
$("stop").addEventListener("click", async () => {
  try {
    await api("stop", {});
    if (!mode) await poll(++pollGeneration);
  } catch (error) {
    status(error.message, true);
  }
});
const emergencyDialog = $("confirm-emergency");
$("emergency").addEventListener("click", () => {
  emergencyDialog.returnValue = "cancel";
  emergencyDialog.showModal();
});
emergencyDialog.addEventListener("close", async () => {
  if (emergencyDialog.returnValue !== "stop" || !canEmergency) return;
  try {
    await api("emergency", {});
    if (!mode) await poll(++pollGeneration);
  } catch (error) {
    status(error.message, true);
  }
});
const wifiDialog = $("configure-wifi");
$("about").addEventListener("click", () => $("app-info").showModal());
$("wifi").addEventListener("click", () => wifiDialog.showModal());
$("cancel-wifi").addEventListener("click", () => wifiDialog.close());
wifiDialog.addEventListener("close", () => $("wifi-form").reset());
$("wifi-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  const settings = Object.fromEntries(new FormData(event.currentTarget));
  wifiDialog.close();
  operationPending = true;
  renderControls();
  try {
    await api("wifi", settings, 18000);
    connection(null);
    status("기체 Wi-Fi 변경을 요청했습니다. 새 Wi-Fi로 연결해 주세요.");
  } catch (error) {
    status(error.message, true);
  } finally {
    operationPending = false;
    renderControls();
  }
});
$("root-target").addEventListener("click", () => {
  insertion = [];
  renderBlocks();
  $("palette").querySelector("button")?.focus();
});
function replaceProject(replacement) {
  blocks = replacement;
  insertion = [];
  update();
}
$("example").addEventListener("click", () => replaceProject(example()));
$("square").addEventListener("click", () => replaceProject(square()));
$("clear").addEventListener("click", () => replaceProject([]));
$("export").addEventListener("click", () => {
  const url = URL.createObjectURL(new Blob([JSON.stringify(project(), null, 2)], { type: "application/json" }));
  const link = document.createElement("a");
  link.href = url;
  link.download = "tello-project.json";
  link.click();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
});
$("import").addEventListener("click", () => $("project-file").click());
$("project-file").addEventListener("change", async (event) => {
  const file = event.target.files[0];
  event.target.value = "";
  if (!file) return;
  try {
    if (file.size > 65536) throw new Error("프로젝트 파일이 너무 큽니다.");
    const imported = parseProject(JSON.parse(await file.text()));
    if (mode) return;
    replaceProject(imported);
    status("프로젝트를 불러왔습니다.");
  } catch (error) {
    status("프로젝트를 읽지 못했습니다. " + error.message, true);
  }
});

renderControls();
(async () => {
  try {
    const [configuration, session] = await Promise.all([fetch("/blocks.json"), fetch("/api/session")]);
    if (!configuration.ok || !session.ok) throw new Error("로컬 서버 연결 실패");
    spec = await configuration.json();
    definitions = spec.blocks;
    const sessionInfo = await session.json();
    token = sessionInfo.token;
    $("quit").hidden = !sessionInfo.desktop;
    document.querySelectorAll("[data-notice]").forEach((link) => {
      link.hidden = !sessionInfo.notices?.includes(link.dataset.notice);
    });
    try {
      const saved = localStorage.getItem(storageKey);
      if (saved) blocks = parseProject(JSON.parse(saved));
    } catch {
      $("project-state").textContent = "저장된 프로젝트를 읽지 못했습니다.";
    }
    renderPalette();
    renderBlocks();
    drawMap();
    await poll();
  } catch {
    status("로컬 서버에 연결할 수 없습니다. server.py를 실행해 주세요.", true);
  }
})();
