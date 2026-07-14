// Web view frontend (docs/12-web-view-design.md, docs/13-web-view-
// implementation.md). No build step, no framework -- a single session
// against the Flask backend's two routes. The action/target picker never
// talks to a second endpoint: it only ever composes plain text into the
// same input box a typed line would use (docs/12 §2), so there is exactly
// one path an action reaches the engine through.

let sessionId = null;
let availableActs = {};

const log = document.getElementById("log");
const locationName = document.getElementById("location-name");
const locationImage = document.getElementById("location-image");
const locationDescription = document.getElementById("location-description");
const recentText = document.getElementById("recent-text");
const actButtons = document.getElementById("act-buttons");
const targetButtons = document.getElementById("target-buttons");
const inputForm = document.getElementById("input-form");
const inputBox = document.getElementById("input-box");
const sendButton = document.getElementById("send-button");

function appendLog(text, cls) {
  const p = document.createElement("p");
  if (cls) p.className = cls;
  p.textContent = text;
  log.appendChild(p);
  log.scrollTop = log.scrollHeight;
}

function renderActions(actions) {
  for (const action of actions) {
    if (action.kind === "print_line" && action.payload.text) {
      appendLog(action.payload.text);
    } else if (action.kind === "describe_location" && action.payload.text) {
      appendLog(`-- ${action.payload.location} --`, "location");
      appendLog(action.payload.text);
    } else if (action.kind === "end_story") {
      appendLog(`THE END (${action.payload.ending})`, "ending");
    }
  }
}

function renderRecentMoment(recent) {
  recentText.textContent = recent && recent.payload && recent.payload.text ? recent.payload.text : "—";
  // Brief highlight so a player notices the panel updated without having
  // to re-read the scrollback (docs/12-web-view-design.md §3).
  recentText.classList.add("flash");
  requestAnimationFrame(() => recentText.classList.remove("flash"));
}

function renderLocation(location, image) {
  locationName.textContent = location ? location.replace(/_/g, " ") : "";
  locationDescription.textContent = "";
  if (image) {
    locationImage.classList.remove("placeholder");
    locationImage.style.backgroundImage = `url(${image})`;
  } else {
    // Required fallback (docs/12-web-view-design.md §1): never a broken
    // image or blank space when no image hint was authored.
    locationImage.classList.add("placeholder");
    locationImage.style.backgroundImage = "";
  }
}

function phraseFor(kind) {
  return kind.replace(/_/g, " ");
}

function renderPicker(acts) {
  availableActs = acts || {};
  actButtons.innerHTML = "";
  targetButtons.innerHTML = "";

  for (const kind of Object.keys(availableActs)) {
    const targets = availableActs[kind];
    const button = document.createElement("button");
    button.type = "button";
    button.className = "act";
    button.textContent = phraseFor(kind);
    // docs/12 §3 suggested greying out an act with no valid target right
    // now -- skipped deliberately: available_acts() returns the same `[]`
    // for "this act never takes a target" (deny, leave) and "this act
    // takes a target but none is valid this turn" (examine, nobody
    // around), and that ambiguity can't be resolved client-side without a
    // backend shape change. Left clickable in both cases; server-side
    // action legality (docs/07-action-legality.md) still protects
    // correctness if the click turns out to be a no-op.
    button.addEventListener("click", () => selectAct(kind, targets, button));
    actButtons.appendChild(button);
  }
}

function selectAct(kind, targets, button) {
  document.querySelectorAll("button.act.selected").forEach((b) => b.classList.remove("selected"));
  targetButtons.innerHTML = "";

  if (targets === null) {
    // Free-text target (e.g. ask_about) -- not enumerable, by design
    // (docs/12-web-view-design.md §4.4). Compose the verb and hand off to
    // the always-present text box rather than pretending a button list
    // could exist here.
    inputBox.value = `${phraseFor(kind)} `;
    inputBox.focus();
    return;
  }

  if (targets.length === 0) {
    inputBox.value = phraseFor(kind);
    inputBox.focus();
    return;
  }

  button.classList.add("selected");
  for (const target of targets) {
    const targetButton = document.createElement("button");
    targetButton.type = "button";
    targetButton.className = "target";
    targetButton.textContent = target.replace(/_/g, " ");
    targetButton.addEventListener("click", () => {
      // Compose, don't submit (docs/12-web-view-design.md §2): the player
      // can see/edit the composed command before sending.
      inputBox.value = `${phraseFor(kind)} ${target}`;
      inputBox.focus();
    });
    targetButtons.appendChild(targetButton);
  }
}

function setInputEnabled(enabled) {
  inputBox.disabled = !enabled;
  sendButton.disabled = !enabled;
}

function applyTurnResponse(data) {
  renderActions(data.actions);
  renderRecentMoment(data.recent_moment);
  renderLocation(data.location, data.location_image);
  renderPicker(data.available_acts);
  setInputEnabled(!data.ended);
  if (data.ended) {
    actButtons.innerHTML = "";
    targetButtons.innerHTML = "";
  }
}

async function startSession() {
  const res = await fetch("/session", { method: "POST" });
  const data = await res.json();
  sessionId = data.session_id;
  applyTurnResponse(data);
}

async function sendTurn(text) {
  appendLog(`> ${text}`, "ambient");
  const res = await fetch(`/session/${sessionId}/turn`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ text }),
  });
  const data = await res.json();
  applyTurnResponse(data);
}

inputForm.addEventListener("submit", (event) => {
  event.preventDefault();
  const text = inputBox.value.trim();
  if (!text || !sessionId) return;
  inputBox.value = "";
  sendTurn(text);
});

startSession();
