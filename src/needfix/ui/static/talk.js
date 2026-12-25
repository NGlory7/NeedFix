"use strict";
/* Talks to the program. Every request needs the token that only the address of the page
   contains, and tells which file the page shows. */

const $ = (id) => document.getElementById(id);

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

/* A body is sent as it is if it is a file, and as JSON otherwise. */
async function ask(path, body) {
  const headers = { "X-NeedFix-Token": token, "X-NeedFix-File": document.body.dataset.file };
  const options = { headers, cache: "no-store" };
  if (body !== undefined) {
    const isFile = body instanceof Blob;
    options.method = "POST";
    headers["Content-Type"] = isFile ? "application/octet-stream" : "application/json";
    options.body = isFile ? body : JSON.stringify(body);
  }
  const answer = await fetch(path, options);
  if (!answer.ok) throw new Refused(await answer.json(), answer.status);
  return answer;
}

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
