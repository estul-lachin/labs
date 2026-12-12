// Screenshots and terminal snippets into the lab README's "My notes" section.
// Paste (⌘V) anywhere on the page, drop a file, or capture a window; describe it; save.
const shotDialog = document.querySelector("#shot-dialog");
const shotForm = document.querySelector("#shot-form");
const shotDrop = document.querySelector("#shot-drop");
const shotPreview = document.querySelector("#shot-preview");
const shotEmpty = document.querySelector("#shot-empty");
const shotFile = document.querySelector("#shot-file");
const shotAlt = document.querySelector("#shot-alt");
const shotSlug = document.querySelector("#shot-slug");
const shotExt = document.querySelector("#shot-ext");
const shotPrivate = document.querySelector("#shot-private");
const shotError = document.querySelector("#shot-error");
const shotSave = document.querySelector("#shot-save");
const notesMessage = document.querySelector("#notes-message");
const noteSelection = document.querySelector("#note-selection");
const lab = dock.dataset.lab;

const extensions = { "image/png": "png", "image/jpeg": "jpg", "image/gif": "gif", "image/webp": "webp" };
let image = null; // the Blob to upload
let previewUrl = null;
let slugEdited = false;

function slugify(text) {
  return text
    .toLowerCase()
    .normalize("NFKD")
    .replace(/[^a-z0-9]+/g, "-")
    .replace(/^-+|-+$/g, "")
    .slice(0, 50)
    .replace(/-+$/, "");
}

function setImage(blob) {
  if (!blob || !extensions[blob.type]) {
    showShotError("That is not a PNG, JPEG, GIF or WebP image.");
    return;
  }
  if (blob.size > 15 * 1024 * 1024) {
    showShotError("That image is larger than 15 MB. Crop it or save it as JPEG.");
    return;
  }
  image = blob;
  if (previewUrl) URL.revokeObjectURL(previewUrl);
  previewUrl = URL.createObjectURL(blob);
  shotPreview.src = previewUrl;
  shotPreview.hidden = false;
  shotEmpty.hidden = true;
  shotExt.textContent = "." + extensions[blob.type];
  shotError.hidden = true;
  shotAlt.focus();
}

function showShotError(message) {
  shotError.textContent = message;
  shotError.hidden = false;
}

function openShot(blob, keep = false) {
  if (!shotDialog.open && keep) shotDialog.showModal();
  if (!shotDialog.open) {
    image = null;
    shotForm.reset();
    slugEdited = false;
    shotPreview.hidden = true;
    shotEmpty.hidden = false;
    shotError.hidden = true;
    shotExt.textContent = ".png";
    shotDialog.showModal();
  }
  if (blob) setImage(blob);
  else shotDrop.focus();
}

function flash(message, ok = true) {
  notesMessage.textContent = message;
  notesMessage.dataset.ok = String(ok);
  notesMessage.hidden = false;
  notesMessage.scrollIntoView({ block: "nearest" });
  clearTimeout(flash.timer);
  flash.timer = setTimeout(() => (notesMessage.hidden = true), 12000);
}

// Re-render the README in place: a full reload would end the terminal session.
async function refreshReading() {
  try {
    const response = await fetch(location.pathname, { cache: "no-store" });
    if (!response.ok) return;
    const page = new DOMParser().parseFromString(await response.text(), "text/html");
    const fresh = page.querySelector("#reading");
    if (!fresh) return;
    document.querySelector("#reading").replaceWith(fresh);
    document.dispatchEvent(new Event("reading-updated"));
    const notes = [...fresh.querySelectorAll("h2")].find((h) => h.textContent.trim() === "My notes");
    const added = notes && nextSectionLastChild(notes);
    const reducedMotion = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    (added || notes)?.scrollIntoView({ behavior: reducedMotion ? "auto" : "smooth", block: "center" });
    if (added) {
      added.classList.add("just-added");
      setTimeout(() => added.classList.remove("just-added"), 2500);
    }
  } catch {
    // The file is already saved; skip in-place refresh if the reload fetch fails.
  }
}

function nextSectionLastChild(heading) {
  let last = null;
  for (let node = heading.nextElementSibling; node && node.tagName !== "H2"; node = node.nextElementSibling)
    last = node;
  return last;
}

// ---- getting an image in

document.querySelector("#shot-open").onclick = () => openShot();
document.querySelector("#shot-browse").onclick = () => shotFile.click();
shotFile.onchange = () => shotFile.files[0] && setImage(shotFile.files[0]);

// ⌘V anywhere on the page: an image on the clipboard opens the dialog with it.
// Text pastes (for example into the terminal) are left alone.
document.addEventListener(
  "paste",
  (event) => {
    if (document.querySelector("dialog[open]:not(#shot-dialog):not(#chat-panel)")) return;
    const item = [...(event.clipboardData?.items || [])].find((i) => i.type.startsWith("image/"));
    if (!item) return;
    event.preventDefault();
    event.stopPropagation();
    openShot(item.getAsFile());
  },
  true,
);

shotDrop.addEventListener("keydown", (event) => {
  if (event.target === shotDrop && (event.key === "Enter" || event.key === " ")) {
    event.preventDefault();
    shotFile.click();
  }
});
shotDrop.addEventListener("dragover", (event) => {
  event.preventDefault();
  shotDrop.classList.add("dragging");
});
shotDrop.addEventListener("dragleave", () => shotDrop.classList.remove("dragging"));
shotDrop.addEventListener("drop", (event) => {
  event.preventDefault();
  shotDrop.classList.remove("dragging");
  const file = [...event.dataTransfer.files].find((f) => f.type.startsWith("image/"));
  if (file) setImage(file);
});

// Capture a window or screen: the browser asks which one, then one frame is kept.
document.querySelector("#shot-capture").onclick = async () => {
  if (!navigator.mediaDevices?.getDisplayMedia) {
    showShotError("This browser cannot capture windows. Paste or drop a screenshot instead.");
    return;
  }
  shotDialog.close("keep"); // reopened with the capture
  let stream;
  try {
    stream = await navigator.mediaDevices.getDisplayMedia({ video: true, audio: false });
    const video = document.createElement("video");
    video.muted = true;
    video.srcObject = stream;
    await video.play();
    await new Promise((resolve) => requestAnimationFrame(() => setTimeout(resolve, 300)));
    const canvas = document.createElement("canvas");
    canvas.width = video.videoWidth;
    canvas.height = video.videoHeight;
    canvas.getContext("2d").drawImage(video, 0, 0);
    const blob = await new Promise((resolve) => canvas.toBlob(resolve, "image/png"));
    openShot(blob, true);
  } catch (error) {
    openShot(null, true);
    if (error.name !== "NotAllowedError") showShotError("Capture failed: " + error.message);
  } finally {
    stream?.getTracks().forEach((track) => track.stop());
  }
};

// ---- describing and saving

function fallbackSlug() {
  const now = new Date();
  const pad = (n) => String(n).padStart(2, "0");
  return "screenshot-" + now.getFullYear() + pad(now.getMonth() + 1) + pad(now.getDate()) +
    "-" + pad(now.getHours()) + pad(now.getMinutes()) + pad(now.getSeconds());
}

shotAlt.addEventListener("input", () => {
  if (!slugEdited) shotSlug.value = slugify(shotAlt.value) || (shotAlt.value.trim() ? fallbackSlug() : "");
});
shotSlug.addEventListener("input", () => {
  slugEdited = true;
});
document.querySelector("#shot-cancel").onclick = () => shotDialog.close("cancel");
shotDialog.addEventListener("close", () => {
  if (shotDialog.returnValue === "keep") return;
  if (previewUrl) URL.revokeObjectURL(previewUrl);
  previewUrl = null;
});

shotForm.addEventListener("submit", async (event) => {
  event.preventDefault();
  if (!image) {
    showShotError("Paste, drop or capture a screenshot first.");
    return;
  }
  shotSave.disabled = true;
  shotError.hidden = true;
  try {
    const query = new URLSearchParams({ alt: shotAlt.value, slug: shotSlug.value });
    const data = await fetchJSON(path + "/screenshot?" + query, {
      method: "POST",
      headers: { "Content-Type": image.type },
      body: image,
    });
    shotDialog.close("saved");
    flash("Saved " + data.path + " and added it to My notes. Commit when you're ready.");
    await refreshReading();
  } catch (error) {
    showShotError(error.message);
  } finally {
    shotSave.disabled = false;
  }
});

// ---- terminal selection as a code block

let savingNote = false;
function updateNoteSelection() {
  noteSelection.disabled = savingNote || panel.hidden;
}
document.addEventListener("terminal-toggled", updateNoteSelection);
updateNoteSelection();

noteSelection.onclick = async () => {
  const text = panel.hidden ? "" : terminal?.getSelection() || "";
  if (!text.trim()) {
    flash("Select some text in the terminal first, then click Add selection to notes.", false);
    return;
  }
  savingNote = true;
  updateNoteSelection();
  try {
    await fetchJSON(path + "/notes", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ text }),
    });
    terminal.clearSelection();
    flash("Added the selection to My notes as a code block.");
    await refreshReading();
  } catch (error) {
    flash(error.message, false);
  } finally {
    savingNote = false;
    updateNoteSelection();
  }
};
