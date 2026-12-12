const dock = document.querySelector("#dock");
const panel = document.querySelector("#terminal");
const toggle = document.querySelector("#toggle");
const retry = document.querySelector("#retry");
const grip = document.querySelector("#grip");
const statusLine = document.querySelector("#status");
const check = document.querySelector("#check");
const results = document.querySelector("#results");
const path = "/labs/" + dock.dataset.lab;
let terminal, fit, socket;
let connected = false;
let checking = false;
let labRunning = false; // set by lifecycle.js from ./lab status

// Checks need a running lab, not an open terminal.
function updateCheck() {
  check.disabled = checking || !labRunning;
}

// fetch() that always yields a readable error, even for non-JSON replies (403 text, proxy pages).
async function fetchJSON(url, options = {}) {
  let response;
  try {
    response = await fetch(url, { cache: "no-store", ...options });
  } catch {
    throw new Error("The workbench server is not reachable. Is ./lab dashboard still running?");
  }
  let data = null;
  try {
    data = await response.json();
  } catch {}
  if (!response.ok || data === null) {
    const detail = data && data.detail;
    throw new Error(
      typeof detail === "string" ? detail : "Request failed (HTTP " + response.status + ")",
    );
  }
  return data;
}

function send(event) {
  if (socket?.readyState === WebSocket.OPEN) socket.send(JSON.stringify(event));
}

function connect() {
  retry.hidden = true;
  // Keep the old output for reference, but mark where the new shell begins.
  if (socket) terminal.write("\r\n\x1b[2m── new session ──\x1b[0m\r\n");
  statusLine.textContent = "Connecting…";
  socket = new WebSocket("ws://" + location.host + path + "/terminal");
  socket.binaryType = "arraybuffer";
  socket.onmessage = ({ data }) => {
    if (typeof data !== "string") {
      terminal.write(new Uint8Array(data));
      return;
    }
    statusLine.textContent = data;
    if (data === "Connected") {
      connected = true;
      send({ type: "resize", cols: terminal.cols, rows: terminal.rows });
    }
  };
  socket.onerror = () => {
    statusLine.textContent = "Connection failed.";
  };
  socket.onclose = () => {
    connected = false;
    if (["Connecting…", "Starting the lab…", "Connected"].includes(statusLine.textContent))
      statusLine.textContent = "Session ended.";
    retry.hidden = panel.hidden;
  };
}

// Leaving the page must end the shell. Chrome can keep a page (and its WebSocket) alive in the
// back/forward cache, so close it explicitly; a restored page shows "Session ended" and Reconnect.
window.addEventListener("pagehide", () => socket?.close());

retry.onclick = () => {
  terminal.focus();
  connect();
};

toggle.onclick = () => {
  const opening = panel.hidden;
  retry.hidden = true;
  panel.hidden = grip.hidden = !opening;
  document.dispatchEvent(new Event("terminal-toggled"));
  toggle.setAttribute("aria-expanded", String(opening));
  toggle.textContent = opening ? "Hide terminal ↓" : "Open terminal ↑";
  if (!opening) return;
  if (!terminal) {
    terminal = new Terminal({
      cursorBlink: true,
      theme: { background: "#101818" },
    });
    fit = new FitAddon.FitAddon();
    terminal.loadAddon(fit);
    terminal.open(panel);
    terminal.onData((data) => {
      if (connected) send({ type: "input", data });
    });
    terminal.onResize(({ cols, rows }) => send({ type: "resize", cols, rows }));
    new ResizeObserver(() => {
      if (!panel.hidden) fit.fit();
    }).observe(panel);
  }
  fit.fit();
  terminal.focus();
  if (!socket || socket.readyState === WebSocket.CLOSED || socket.readyState === WebSocket.CLOSING)
    connect();
};

function resize(height) {
  panel.style.height =
    Math.max(80, Math.min(innerHeight * 0.65, height)) + "px";
}
grip.onpointerdown = (event) => grip.setPointerCapture(event.pointerId);
grip.onpointermove = (event) => {
  if (grip.hasPointerCapture(event.pointerId))
    resize(
      panel.offsetHeight + grip.getBoundingClientRect().top - event.clientY,
    );
};
grip.onkeydown = (event) => {
  if (["ArrowUp", "ArrowDown"].includes(event.key)) {
    event.preventDefault();
    resize(panel.offsetHeight + (event.key === "ArrowUp" ? 24 : -24));
  }
};

let hintRequests = new AbortController();
function cancelHints() {
  hintRequests.abort();
  hintRequests = new AbortController();
}
window.addEventListener("pagehide", cancelHints);

function addHintButton(line, row) {
  const button = document.createElement("button");
  button.type = "button";
  button.className = "ai-hint-button";
  button.textContent = "Ask local AI";
  button.title = "Ask for a hint. Select terminal text first to include it.";
  const reply = document.createElement("div");
  reply.className = "ai-hint-reply";
  button.onclick = async () => {
    const selection = panel.hidden ? "" : terminal?.getSelection() || "";
    if (selection.length > 4000) {
      reply.textContent = "Select up to 4,000 characters and try again.";
      return;
    }
    const { signal } = hintRequests;
    button.disabled = true;
    reply.textContent = "Thinking locally…";
    try {
      const data = await fetchJSON(path + "/hint", {
        method: "POST", signal,
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          section: row.section || "", check: row.desc, grader_hint: row.hint || "", selection,
        }),
      });
      reply.replaceChildren(renderAIReply(data.hint));
      if (data.truncated) reply.append(" — Hint cut short.");
      const follow = document.createElement("button");
      follow.type = "button";
      follow.className = "ai-hint-button";
      follow.textContent = "Continue in chat";
      const answer = { role: "assistant", content: data.hint };
      follow.onclick = () => {
        openChat(follow);
        if (chatSend.disabled) {
          chatStatus.textContent = "Wait for the current reply, then choose Continue in chat again.";
          return;
        }
        const context = [
          row.section, "Failed check: " + row.desc,
          row.hint && "Grader hint: " + row.hint,
          selection && "Selected terminal output:\n" + selection,
        ].filter(Boolean).join("\n");
        continueFromHint(context, answer, data.truncated);
      };
      reply.append(follow);
    } catch (error) {
      reply.textContent = signal.aborted ? "Hint cancelled." : error.message;
    } finally {
      button.disabled = false;
    }
  };
  line.append(button, reply);
}

check.onclick = async () => {
  cancelHints();
  checking = true;
  updateCheck();
  results.hidden = false;
  results.textContent = "Checking…";
  try {
    const data = await fetchJSON(path + "/check", { method: "POST" });
    const { pass, fail, recorded } = data.summary;
    const details = document.createElement("details");
    details.open = fail > 0;
    const title = document.createElement("summary");
    title.textContent =
      fail === 0 ? "All passed: " + pass + "/" + pass : pass + " passed · " + fail + " remaining";
    title.dataset.ok = String(fail === 0);
    details.append(title);
    let section;
    for (const row of data.checks) {
      if (row.section !== section) {
        section = row.section;
        const heading = document.createElement("p");
        heading.className = "check-section";
        heading.textContent = section;
        details.append(heading);
      }
      const line = document.createElement("div");
      line.dataset.ok = String(row.ok);
      line.textContent = (row.ok ? "✓ " : "✗ ") + row.desc;
      if (!row.ok && row.hint) {
        const hint = document.createElement("span");
        hint.className = "hint";
        hint.textContent = " — " + row.hint;
        line.append(hint);
      }
      if (!row.ok) addHintButton(line, row);
      details.append(line);
    }
    const nodes = [details];
    if (recorded) {
      const note = document.createElement("p");
      note.className = "recorded";
      note.textContent =
        "Pass recorded in progress.jsonl. Commit it to publish on uig.me/labs.";
      nodes.push(note);
    }
    results.replaceChildren(...nodes);
  } catch (error) {
    results.textContent = error.message;
  } finally {
    checking = false;
    updateCheck();
  }
};
