"use strict";
/* The repair screen. It shows what the program knows and sends the decisions back.
   All texts come from the program, and nothing is loaded from any other place. */

const $ = (id) => document.getElementById(id);
const THUMB_WIDTH = 480;
const FIRST_CHOICES = 6;
const LINES = 6;

let texts = {};
let file = { name: "", kind: "", length: 0 };
let view = null;
let mode = "choose"; // or "own", when bytes are chosen by hand
let picked = 0;
let more = false; // whether all choices are shown
let selected = null; // { offset, length } of what would be deleted
let shown = null; // index of the cut that is looked at
let focus = 0; // the first byte of interest
let aimed = null; // the row that the keyboard points at
let dragFrom = null;
let busy = false;
let saving = false;
let returnFocus = false; // whether the buttons in use were replaced by new ones

/* --- talking to the program ---------------------------------------------- */

const token = (() => {
  const given = location.hash.slice(1);
  if (given) {
    sessionStorage.setItem("needfix", given);
    history.replaceState(null, "", location.pathname);
  }
  return given || sessionStorage.getItem("needfix") || "";
})();

class Refused extends Error {
  constructor(answer, status) {
    super(answer.error);
    this.reason = answer.reason;
    this.status = status;
  }
}

async function ask(path, body) {
  const options = { headers: { "X-NeedFix-Token": token }, cache: "no-store" };
  if (body !== undefined) {
    options.method = "POST";
    options.headers["Content-Type"] = "application/json";
    options.body = JSON.stringify(body);
  }
  const answer = await fetch(path, options);
  if (!answer.ok) throw new Refused(await answer.json(), answer.status);
  return answer;
}

const pictures = new Map(); // address -> promise of a blob address, for one version

function picture(query) {
  const path = "/api/picture?" + new URLSearchParams(query);
  if (!pictures.has(path)) {
    pictures.set(path, ask(path).then((a) => a.blob()).then((b) => URL.createObjectURL(b)));
  }
  return pictures.get(path);
}

/* Pictures of the old view may still be loading, so they are released a little later. */
function forgetPictures() {
  const old = [...pictures.values()];
  pictures.clear();
  setTimeout(() => old.forEach((address) => address.then(URL.revokeObjectURL, () => {})), 5000);
}

/* --- helpers -------------------------------------------------------------- */

const say = (key, values = {}) =>
  texts[key].replace(/\{(\w+)\}/g, (_, name) => String(values[name]));
const place = (offset) => "0x" + offset.toString(16).toUpperCase().padStart(8, "0");
const same = (a, b) => a && b && a.offset === b.offset && a.length === b.length;
const inside = (i, piece) => i >= piece.offset && i < piece.offset + piece.length;
const working = () => view.phase === "working" || busy;
const complete = () => view.phase === "solved" || view.phase === "opens";
const rowText = (row) => row + 1;

function element(name, className, text) {
  const made = document.createElement(name);
  if (className) made.className = className;
  if (text !== undefined) made.textContent = text;
  return made;
}

function button(text, className, action) {
  const made = element("button", className, text);
  made.type = "button";
  made.onclick = action;
  return made;
}

function note(text, ...buttons) {
  $("note").replaceChildren(element("span", "", text), ...buttons);
  $("note").hidden = false;
}

/* --- decisions ------------------------------------------------------------ */

async function act(path, body) {
  if (busy) return;
  busy = true;
  draw();
  try {
    const next = await (await ask(path, { version: view.version, ...body })).json();
    $("note").hidden = true;
    busy = false;
    take(next);
  } catch (error) {
    busy = false;
    note(error instanceof Refused ? error.message : texts.lost);
  }
  draw(); // the new view may have come another way already
}

const cut = () => selected && !working() && act("/api/cut", selected);
const undo = () => view.can_undo && !busy && act("/api/undo", {});
const lookAt = (row) => view.can_guess && !working() && act("/api/look", { row });

async function save(force) {
  if (saving) return;
  saving = true;
  drawTop();
  try {
    const { path, outcome } = await (await ask("/api/save", { force })).json();
    note(say(outcome === "verified" ? "saved" : "saved_partial", { path }));
  } catch (error) {
    if (error.reason !== "exists") {
      note(error instanceof Refused ? error.message : texts.lost);
      return;
    }
    const cancel = button(texts.cancel, "", () => ($("note").hidden = true));
    note(error.message, button(texts.overwrite, "", () => save(true)), cancel);
  } finally {
    saving = false;
    drawTop();
  }
}

/* A new view from the program. */
function take(next) {
  if (view && next.version <= view.version) return;
  const before = view;
  view = next;
  forgetPictures();
  shown = null;
  aimed = null;
  more = false;
  picked = 0;
  selected = null;
  mode = "choose";
  if (view.phase === "asking") {
    select(0);
  } else if (view.phase === "stuck" && view.place && !view.can_guess) {
    startOwn();
  }
  if (view.broken_at !== null && !selected) focus = view.broken_at;
  if (before && before.phase !== view.phase && complete()) focus = 0;
  draw();
}

function select(index) {
  const choice = view.choices[index];
  if (!choice) return;
  picked = index;
  shown = null;
  mode = "choose";
  if (index >= FIRST_CHOICES) more = true;
  selected = { offset: choice.offset, length: choice.length };
  focus = selected.offset;
}

function startOwn() {
  mode = "own";
  shown = null;
  if (!selected) {
    const [first, length] = view.place;
    const offset = Math.min(view.broken_at ?? first, first + length - 1);
    choose(offset, Math.min(8, first + length - offset));
  }
  focus = selected.offset;
}

/* Bytes chosen by hand always stay inside of the damaged part. */
function choose(offset, length) {
  const [first, size] = view.place;
  const start = Math.max(first, Math.min(offset, first + size - 1));
  selected = { offset: start, length: Math.max(1, Math.min(length, first + size - start)) };
}

function nudge(offset, length) {
  if (!selected || working()) return;
  choose(selected.offset + offset, selected.length + length);
  mode = "own";
  focus = selected.offset;
  draw();
}

/* --- drawing: the top ------------------------------------------------------ */

function drawTop() {
  const size = view.size ? { width: view.size[0], height: view.size[1] } : null;
  $("name").textContent = file.name;
  $("kind").textContent = say(size ? "kind_size" : "kind", { kind: file.kind, ...size });
  const gone = view.cuts.reduce((sum, one) => sum + one.length, 0);
  const total = view.surplus;
  const text = total === 0 ? "left_none" : gone >= total ? "left_all" : "left";
  $("left").textContent = say(text, { total, gone });
  $("gauge").style.width = total ? Math.min(100, (gone / total) * 100) + "%" : "0";
  const done = view.phase === "solved";
  document.body.classList.toggle("done", done);
  $("undo").disabled = !view.can_undo || busy;
  $("save").textContent = complete() ? texts.save : texts.save_as_is;
  $("save").className = complete() ? "solid" : "plain";
  $("save").disabled = saving || !view.size;
}

/* --- drawing: the picture -------------------------------------------------- */

let wanted = "";

async function drawPicture() {
  const image = $("picture");
  if (!view.size) {
    image.hidden = true;
    $("caption").textContent = view.phase === "working" ? "" : texts.no_picture;
    return;
  }
  const [width, height] = view.size;
  $("paper").style.aspectRatio = `${width} / ${height}`;
  const trial = selected && shown === null && !working();
  const query = { v: view.version, ...(trial ? selected : {}) };
  const key = JSON.stringify(query);
  wanted = key;
  $("caption").textContent =
    complete()
      ? texts.caption_done
      : shown !== null
        ? say("caption_cut", view.cuts[shown])
        : trial
          ? say("caption_trial", selected)
          : texts.caption_now;
  try {
    const address = await picture(query);
    if (wanted !== key) return; // something else is to be seen by now
    image.src = address;
    image.hidden = false;
  } catch {
    if (wanted === key) image.hidden = true;
  }
}

function drawMarks() {
  const frame = $("frame");
  const hadFocus = document.activeElement?.dataset?.mark;
  frame.querySelectorAll(".notch").forEach((notch) => notch.remove());
  frame.classList.toggle("pointing", view.can_guess && !working() && mode === "choose");
  $("fault").hidden = true;
  $("aim").hidden = true;
  if (!view.size) return;
  const height = view.size[1];
  const marks = [];
  const mark = (row, notch, name) => {
    notch.dataset.mark = name;
    marks.push([(row / height) * 100, notch]);
  };
  /* Marks keep a distance, but never leave the picture, however many there are. */
  const spread = () => {
    marks.sort((a, b) => a[0] - b[0]);
    const gap = Math.min(7, 100 / marks.length);
    let top = -gap;
    marks.forEach((one) => (one[0] = top = Math.max(one[0], top + gap)));
    marks.forEach(([wish, notch], i) => {
      notch.style.top = Math.min(wish, 100 - (marks.length - 1 - i) * gap) + "%";
      frame.append(notch);
      if (hadFocus === notch.dataset.mark) notch.focus();
    });
  };
  const done = view.phase === "solved";
  view.cuts.forEach((one, index) => {
    if (one.row === null) return;
    const text = say(done ? "proven_label" : "cut_label", one);
    const notch = button(text, "notch" + (done ? " sure" : ""), () => {
      shown = shown === index ? null : index;
      if (shown !== null) focus = one.offset;
      draw();
    });
    const title = say("cut_title", { length: one.length, place: place(one.offset) });
    notch.title = title;
    notch.setAttribute("aria-label", title);
    notch.setAttribute("aria-pressed", String(shown === index));
    mark(one.row, notch, "cut" + index);
  });
  const broken = aimed ?? view.broken_row;
  if (complete() || broken === null) {
    spread();
    return;
  }
  $("fault").hidden = false;
  $("fault").style.top = (broken / height) * 100 + "%";
  const notch = button("?", "notch ask", () => {});
  notch.title = say("row", { row: rowText(broken) });
  notch.setAttribute("aria-label", texts.broken_title);
  if (view.can_guess && !working()) {
    /* With the arrow keys the mark goes to another row, and Enter searches there. */
    notch.setAttribute("role", "slider");
    notch.setAttribute("aria-valuemin", "1");
    notch.setAttribute("aria-valuemax", String(height));
    notch.setAttribute("aria-valuenow", String(rowText(broken)));
    notch.setAttribute("aria-valuetext", notch.title);
    notch.onclick = () => lookAt(aimed ?? view.broken_row);
    notch.onkeydown = (event) => {
      const step = { ArrowUp: -1, ArrowDown: 1, PageUp: -10, PageDown: 10 }[event.key];
      if (!step) return;
      event.preventDefault();
      aimed = Math.max(0, Math.min(height - 1, broken + step));
      drawMarks();
      $("caption").textContent = say("row", { row: rowText(aimed) });
    };
  }
  mark(broken, notch, "broken");
  spread();
}

const rowUnder = (event) => {
  const box = $("paper").getBoundingClientRect();
  const row = Math.floor(((event.clientY - box.top) / box.height) * view.size[1]);
  return Math.max(0, Math.min(view.size[1] - 1, row));
};
const canPoint = () => view && view.size && view.can_guess && !working() && mode === "choose";

/* --- drawing: the question -------------------------------------------------- */

function drawPanel() {
  const panel = $("panel");
  const row = element("div", "row");
  const title = element("h2");
  const about = element("p");
  panel.className = "ask-panel" + (complete() ? " result" : "");
  if (working()) {
    const wait = element("div", "work", texts[view.size ? "working" : "working_first"]);
    if (view.broken_row !== null) {
      wait.textContent = say("working_row", { row: rowText(view.broken_row) });
    }
    wait.append(element("i"));
    panel.replaceChildren(wait);
    return;
  }
  const own = () => {
    startOwn();
    draw();
  };
  const hint = element("p", "hint", view.unsure ? texts.ask_unsure : texts.ask_elsewhere);

  if (complete()) {
    const [passed, total] = view.checks;
    const proven = view.phase === "solved";
    title.textContent = proven ? texts.done : texts.opens;
    about.textContent = proven ? say("done_about", { passed, total }) : texts.opens_about;
    const log = element("ol", "log");
    view.cuts.forEach((one, index) => {
      const line = element("li");
      const entry = say("log_entry", { length: one.length, place: place(one.offset) });
      line.append(
        element("span", "", String(index + 1)),
        element("span", "", entry),
        element("span", "", texts["by_" + one.by]),
      );
      log.append(line);
    });
    row.append(button(proven ? texts.save_clean : texts.save, "solid", () => save(false)));
    panel.replaceChildren(title, about, log, row, element("p", "keys", texts.original_stays));
    return;
  }
  if (!view.place) {
    title.textContent = texts.hopeless;
    about.textContent = view.error || texts.hopeless_about;
    panel.replaceChildren(title, about);
    return;
  }
  if (mode === "own") {
    title.textContent = texts.own;
    about.textContent = texts.own_about;
    row.append(button(say("delete_own", selected), "solid", cut));
    if (view.choices.length) {
      const back = () => {
        select(picked);
        draw();
      };
      row.append(button(texts.back_to_choices, "plain", back));
    }
    panel.replaceChildren(title, about, row);
    if (!view.can_guess) panel.append(element("p", "hint", texts.own_only));
    return;
  }
  if (view.phase === "stuck") {
    title.textContent = texts.stuck;
    about.textContent = view.error || texts.stuck_about;
    if (view.can_undo) row.append(button(texts.undo_last, "solid", undo));
    row.append(button(texts.go_on, "plain", own));
    panel.replaceChildren(title, about, row, hint);
    return;
  }

  title.textContent = texts.ask;
  about.textContent = say("ask_about", { row: rowText(view.broken_row ?? 0) });
  const sheet = element("div", "sheet");
  sheet.setAttribute("role", "radiogroup");
  sheet.setAttribute("aria-label", texts.choices);
  const count = more ? view.choices.length : Math.min(FIRST_CHOICES, view.choices.length);
  for (let index = 0; index < count; index++) sheet.append(drawChoice(index));
  panel.replaceChildren(title, about, sheet);
  if (count < view.choices.length) {
    const show = () => {
      more = true;
      draw();
    };
    const rest = view.choices.length - count;
    row.append(button(say("more", { count: rest }), "plain", show));
  }
  const text = selected ? say("delete", selected) : texts.delete_none;
  const remove = button(text, "solid", cut);
  remove.disabled = !selected;
  row.prepend(remove);
  row.append(button(texts.none_fits, "plain", own));
  panel.append(row, hint, element("p", "keys", texts.keys));
}

function drawChoice(index) {
  const choice = view.choices[index];
  const [width, height] = view.size;
  const rows = Math.max(16, Math.round(width * 0.19));
  const top = Math.max(0, Math.min(height - rows, (view.broken_row ?? 0) - Math.round(rows / 3)));
  const chosen = index === picked && same(selected, choice);
  const made = button("", "choice", () => {
    select(index);
    draw();
  });
  made.ondblclick = cut;
  made.dataset.choice = index;
  made.tabIndex = chosen || (picked >= view.choices.length && index === 0) ? 0 : -1;
  made.setAttribute("role", "radio");
  made.setAttribute("aria-checked", String(chosen));
  const values = { number: index + 1, length: choice.length, place: place(choice.offset) };
  made.setAttribute("aria-label", say("choice_title", values));
  const image = element("img");
  image.alt = "";
  image.width = Math.min(THUMB_WIDTH, width);
  image.height = Math.round((image.width * Math.min(rows, height)) / width);
  const { offset, length } = choice;
  picture({ v: view.version, offset, length, top, rows, width: THUMB_WIDTH })
    .then((address) => (image.src = address))
    .catch(() => {});
  const label = element("span", "", say("choice", choice));
  if (index < 9) label.append(element("kbd", "", String(index + 1)));
  made.append(image, label);
  return made;
}

/* --- drawing: the bytes ----------------------------------------------------- */

const cached = { first: 0, bytes: new Uint8Array() };
const perLine = () => (innerWidth < 620 ? 8 : innerWidth < 1080 ? 16 : 24);

async function drawBytes() {
  const cutShown = shown === null ? null : view.cuts[shown];
  const editing = !cutShown && selected && !working() && !complete();
  $("startStep").hidden = $("lengthStep").hidden = !editing;
  $("putBack").hidden = !cutShown || cutShown.final || complete();
  const current = cutShown || (editing ? selected : null);
  const key = cutShown ? "hex_deleted" : "hex_chosen";
  $("hexTitle").textContent = current
    ? say(key, { length: current.length, place: place(current.offset) })
    : texts.bytes;
  if (editing) {
    if (document.activeElement !== $("start")) $("start").value = place(selected.offset);
    $("length").textContent = selected.length;
  }
  const per = perLine();
  const lastLine = Math.floor((file.length - 1) / per) - LINES + 1;
  const line = Math.max(0, Math.min(lastLine, Math.floor(focus / per) - 2));
  const first = line * per;
  const count = Math.min(LINES * per, file.length - first);
  $("earlier").disabled = first === 0;
  $("later").disabled = first + count >= file.length;
  if (first < cached.first || first + count > cached.first + cached.bytes.length) {
    const from = Math.max(0, first - 1500);
    try {
      const answer = await ask(`/api/bytes?start=${from}&count=4000`);
      cached.bytes = new Uint8Array(await answer.arrayBuffer());
      cached.first = from;
    } catch {
      return;
    }
    if (dragFrom === null) drawBytes(); // the focus may have moved
    return;
  }
  const lines = [];
  for (let start = first; start < first + count; start += per) {
    const made = element("div", "line");
    made.append(element("b", "", start.toString(16).toUpperCase().padStart(8, "0")));
    let letters = "";
    for (let i = start; i < Math.min(start + per, first + count); i++) {
      const value = cached.bytes[i - cached.first];
      const byte = element("span", "byte", value.toString(16).toUpperCase().padStart(2, "0"));
      if (editing && inside(i, selected)) byte.classList.add("pick");
      else if (view.cuts.some((one) => inside(i, one))) byte.classList.add("gone");
      byte.dataset.at = i;
      made.append(byte);
      letters += value > 31 && value < 127 ? String.fromCharCode(value) : ".";
    }
    made.append(element("em", "", letters));
    lines.push(made);
  }
  $("hex").replaceChildren(...lines);
}

function turn(lines) {
  focus = Math.max(0, Math.min(file.length - 1, focus + lines * perLine()));
  drawBytes();
}

/* --- everything together ---------------------------------------------------- */

function draw() {
  const choice = document.activeElement?.dataset?.choice;
  returnFocus ||= $("panel").contains(document.activeElement);
  drawTop();
  drawPanel();
  drawPicture();
  drawMarks();
  drawBytes();
  if (choice !== undefined) {
    $("panel").querySelector(`[data-choice="${picked}"]`)?.focus();
  }
  /* Whoever uses the keyboard goes on where the last question was answered. */
  const next = $("panel").querySelector("[aria-checked=true], .solid, .plain");
  if (document.activeElement !== document.body) returnFocus = false;
  else if (returnFocus && next) next.focus({ preventScroll: true });
  /* Screen readers hear the question once, not every change in the panel. */
  const words = [...$("panel").querySelectorAll("h2, .work, h2 + p")].map((e) => e.textContent);
  if ($("news").textContent !== words.join(". ")) $("news").textContent = words.join(". ");
}

const byteUnder = (event) => {
  const at = document.elementFromPoint(event.clientX, event.clientY)?.dataset?.at;
  return at === undefined ? null : Number(at);
};

function listen() {
  $("undo").onclick = undo;
  $("save").onclick = () => save(false);
  $("startDown").onclick = () => nudge(-1, 0);
  $("startUp").onclick = () => nudge(1, 0);
  $("lengthDown").onclick = () => nudge(0, -1);
  $("lengthUp").onclick = () => nudge(0, 1);
  $("earlier").onclick = () => turn(-LINES);
  $("later").onclick = () => turn(LINES);
  $("putBack").onclick = () => shown !== null && act("/api/put-back", { index: shown });
  $("start").onchange = () => {
    const offset = parseInt($("start").value, 16);
    if (selected && Number.isSafeInteger(offset)) nudge(offset - selected.offset, 0);
    $("start").value = place(selected.offset);
  };

  $("paper").onclick = (event) => canPoint() && lookAt(rowUnder(event));
  $("paper").onpointermove = (event) => {
    if (!canPoint()) return;
    const row = rowUnder(event);
    $("aim").hidden = false;
    $("aim").style.top = (row / view.size[1]) * 100 + "%";
    $("caption").textContent = say("caption_point", { row: rowText(row) });
  };
  $("paper").onpointerleave = () => {
    $("aim").hidden = true;
    if (view) drawPicture();
  };

  $("hex").onpointerdown = (event) => {
    const at = byteUnder(event);
    if (at === null || working() || !view.place) return;
    const [first, length] = view.place;
    if (at < first || at >= first + length) return;
    dragFrom = at;
    shown = null;
    mode = "own";
    choose(at, 1);
    drawBytes();
  };
  addEventListener("pointermove", (event) => {
    const at = dragFrom === null ? null : byteUnder(event);
    if (at === null) return;
    choose(Math.min(dragFrom, at), Math.abs(at - dragFrom) + 1);
    drawBytes();
  });
  addEventListener("pointerup", () => {
    if (dragFrom === null) return;
    dragFrom = null;
    draw();
  });

  addEventListener("keydown", (event) => {
    if (!view || event.target instanceof HTMLInputElement) return;
    const onChoice = event.target.dataset?.choice !== undefined;
    const choosing = view.phase === "asking" && mode === "choose" && !busy;
    if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === "z") {
      event.preventDefault();
      undo();
    } else if (event.ctrlKey || event.metaKey || event.altKey) {
      return;
    } else if (/^[1-9]$/.test(event.key) && choosing) {
      select(Number(event.key) - 1);
      draw();
    } else if (event.key.startsWith("Arrow") && onChoice && choosing) {
      event.preventDefault();
      const step = event.key === "ArrowRight" || event.key === "ArrowDown" ? 1 : -1;
      const count = more ? view.choices.length : Math.min(FIRST_CHOICES, view.choices.length);
      select((picked + step + count) % count);
      draw();
    } else if (event.key === "Enter" && (onChoice || !(event.target instanceof HTMLButtonElement))) {
      event.preventDefault();
      cut();
    }
  });
  let width = perLine();
  addEventListener("resize", () => {
    if (perLine() === width) return;
    width = perLine();
    if (view) drawBytes();
  });
}

async function follow() {
  for (;;) {
    try {
      take(await (await ask("/api/view?after=" + (view ? view.version : 0))).json());
      if (!$("note").hidden && $("note").dataset.lost) $("note").hidden = true;
      delete $("note").dataset.lost;
    } catch {
      note(texts.lost);
      $("note").dataset.lost = "yes";
      await new Promise((resolve) => setTimeout(resolve, 2000));
    }
  }
}

(async () => {
  try {
    const start = await (await ask("/api/start")).json();
    texts = start.texts;
    file = start;
  } catch (error) {
    const { noKey, lost } = document.body.dataset;
    note(error instanceof Refused && error.status === 403 ? noKey : lost);
    return;
  }
  document.title = say("title", { name: file.name });
  listen();
  follow();
})();
