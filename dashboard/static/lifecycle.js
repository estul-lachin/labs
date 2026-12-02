const stateLabel = document.querySelector("#lab-state");
const actionButton = document.querySelector("#lab-action");
const resetButton = document.querySelector("#lab-reset");
const stopDialog = document.querySelector("#stop-dialog");
const resetDialog = document.querySelector("#reset-dialog");
const labError = document.querySelector("#lab-error");
let running = false;
let updating = false;
let revision = 0;

function showState(state) {
  running = state.any_running;
  labRunning = state.running && !state.partial;
  updateCheck();
  stateLabel.textContent = state.partial
    ? "Partially running"
    : running
      ? "Running"
      : state.state === "absent"
        ? "Not created"
        : "Stopped";
  stateLabel.dataset.running = String(running);
  actionButton.textContent = running ? "Stop lab" : "Start lab";
  actionButton.disabled = false;
  resetButton.disabled = state.state === "absent"; // nothing to reset; Start builds it fresh
}

function readState(action) {
  return fetchJSON(path + "/" + action, {
    method: action === "status" ? "GET" : "POST",
  });
}

function showError(message, source) {
  labError.textContent = message;
  labError.dataset.source = source;
  labError.hidden = false;
}

async function refreshState() {
  if (updating || document.hidden) return;
  const current = ++revision;
  try {
    const state = await readState("status");
    if (current !== revision) return;
    showState(state);
    if (labError.dataset.source === "status") labError.hidden = true;
  } catch (error) {
    if (current !== revision) return;
    stateLabel.textContent = "Status unavailable";
    delete stateLabel.dataset.running;
    actionButton.disabled = resetButton.disabled = true;
    labRunning = false;
    updateCheck();
    showError(error.message, "status");
  }
}

const progressText = {
  start: "Starting… (the first start builds the image and can take a minute)",
  stop: "Stopping…",
  reset: "Resetting to a fresh environment…",
};

async function changeState(action) {
  if (updating) return;
  updating = true;
  revision++;
  actionButton.disabled = resetButton.disabled = true;
  dock.inert = true;
  labError.hidden = true;
  stateLabel.textContent = progressText[action];
  try {
    showState(await readState(action));
    if (action !== "start") {
      // Stop and reset end every shell of this lab. After a stop, close the panel so that
      // Reconnect does not start the lab again; after a reset it offers a fresh shell.
      if (action === "stop") {
        if (!panel.hidden) toggle.click();
        statusLine.textContent = "";
      }
      cancelHints();
      chatRequest?.abort();
      results.hidden = true;
    }
  } catch (error) {
    showError(error.message, "action");
  } finally {
    dock.inert = false;
    updating = false;
    await refreshState();
  }
}

function confirmThen(dialog, action) {
  dialog.returnValue = "cancel";
  dialog.showModal();
  dialog.addEventListener(
    "close",
    () => {
      if (dialog.returnValue === "confirm") changeState(action);
    },
    { once: true },
  );
}

actionButton.onclick = () => {
  if (running) confirmThen(stopDialog, "stop");
  else changeState("start");
};
resetButton.onclick = () => confirmThen(resetDialog, "reset");

window.addEventListener("focus", refreshState);
document.addEventListener("visibilitychange", refreshState);
new MutationObserver(refreshState).observe(statusLine, { childList: true });
setInterval(refreshState, 8000);
refreshState();
