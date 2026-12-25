"use strict";
/* The page on which a damaged file is dropped. The file only goes to the program on this
   computer. */

const drop = $("drop");
const { opening, dropNow, drop: dropText, oneOnly, unreadable, lost, noKey } = document.body.dataset;
let busy = false;

function show(state) {
  drop.classList.toggle("ready", state === "ready");
  drop.classList.toggle("busy", state === "busy");
  $("call").textContent = { ready: dropNow, busy: opening }[state] ?? dropText;
}

async function open(files) {
  if (busy) return;
  if (!files.length) return show(); // text was dropped, for example
  if (files.length > 1) {
    note(oneOnly);
    show();
    return;
  }
  busy = true;
  $("note").hidden = true;
  show("busy");
  let content;
  try {
    content = new Blob([await files[0].arrayBuffer()]);
  } catch {
    busy = false; // it is a folder, or it was moved
    show();
    return note(unreadable);
  }
  try {
    await ask("/api/open?" + new URLSearchParams({ name: files[0].name }), content);
    location.reload();
  } catch (error) {
    busy = false;
    show();
    $("pick").value = ""; // the same file can be chosen again
    note(!(error instanceof Refused) ? lost : error.status === 403 ? noKey : error.message);
  }
}

$("pick").onchange = () => open($("pick").files);
/* A file that misses the field must not replace the page. */
addEventListener("dragover", (event) => {
  event.preventDefault();
  if (!busy) show("ready");
});
addEventListener("dragleave", (event) => {
  if (!event.relatedTarget && !busy) show();
});
addEventListener("drop", (event) => {
  event.preventDefault();
  open(event.dataTransfer.files);
});
