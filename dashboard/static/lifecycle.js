const stateLabel = document.querySelector("#lab-state");
const actionButton = document.querySelector("#lab-action");
const stopDialog = document.querySelector("#stop-dialog");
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
}

function readState(action) {
  return fetchJSON(path + "/" + action, {
    method: action === "status" ? "GET" : "POST",
  });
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
    actionButton.disabled = true;
    labRunning = false;
    updateCheck();
    labError.textContent = error.message;
    labError.dataset.source = "status";
    labError.hidden = false;
  }
}

async function changeState(action) {
  if (updating) return;
  updating = true;
  revision++;
  actionButton.disabled = true;
  dock.inert = true;
  labError.hidden = true;
  stateLabel.textContent = action === "stop" ? "Stopping…" : "Starting…";
  try {
    showState(await readState(action));
    if (action === "stop") {
      if (!panel.hidden) toggle.click();
      results.hidden = true;
      statusLine.textContent = "";
    }
  } catch (error) {
    labError.textContent = error.message;
    labError.dataset.source = "action";
    labError.hidden = false;
  } finally {
    dock.inert = false;
    updating = false;
    await refreshState();
  }
}

actionButton.onclick = () => {
  if (running) {
    stopDialog.returnValue = "cancel";
    stopDialog.showModal();
  } else {
    changeState("start");
  }
};
stopDialog.addEventListener("close", () => {
  if (stopDialog.returnValue === "stop") changeState("stop");
});
window.addEventListener("focus", refreshState);
document.addEventListener("visibilitychange", refreshState);
new MutationObserver(refreshState).observe(statusLine, {childList: true});
setInterval(refreshState, 8000);
refreshState();
