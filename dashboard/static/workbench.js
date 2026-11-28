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

function send(event) {
  if (socket?.readyState === WebSocket.OPEN) socket.send(JSON.stringify(event));
}

function connect() {
  retry.hidden = true;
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
      check.disabled = checking;
      send({ type: "resize", cols: terminal.cols, rows: terminal.rows });
    }
  };
  socket.onerror = () => {
    statusLine.textContent = "Connection failed.";
  };
  socket.onclose = () => {
    connected = false;
    check.disabled = true;
    if (["Connecting…", "Starting the lab…", "Connected"].includes(statusLine.textContent))
      statusLine.textContent = "Session ended.";
    retry.hidden = panel.hidden;
  };
}

retry.onclick = () => {
  terminal.focus();
  connect();
};

toggle.onclick = () => {
  const opening = panel.hidden;
  retry.hidden = true;
  panel.hidden = grip.hidden = !opening;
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
  if (!socket || socket.readyState === WebSocket.CLOSED) connect();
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

check.onclick = async () => {
  checking = check.disabled = true;
  results.hidden = false;
  results.textContent = "Checking…";
  try {
    const response = await fetch(path + "/check", { method: "POST" });
    const data = await response.json();
    if (!response.ok) throw new Error(data.detail || "Check failed");
    const details = document.createElement("details");
    details.open = true;
    const title = document.createElement("summary");
    title.textContent =
      data.summary.pass + " passed · " + data.summary.fail + " remaining";
    details.append(title);
    for (const row of data.checks) {
      const line = document.createElement("div");
      line.textContent =
        (row.ok ? "✓ " : "✗ ") +
        row.desc +
        (!row.ok && row.hint ? " — " + row.hint : "");
      details.append(line);
    }
    results.replaceChildren(details);
  } catch (error) {
    results.textContent = error.message;
  } finally {
    checking = false;
    check.disabled = !connected;
  }
};
