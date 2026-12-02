const chatPanel = document.querySelector("#chat-panel");
const chatOpen = document.querySelector("#chat-open");
const chatLog = document.querySelector("#chat-log");
const chatDraft = document.querySelector("#chat-draft");
const chatStatus = document.querySelector("#chat-status");
const chatForm = document.querySelector("#chat-form");
const chatSend = document.querySelector("#chat-send");
const chatAttach = document.querySelector("#chat-attach");
const chatHistory = [];
const historyLimit = 14; // Seven completed exchanges, plus the new question in each request.
const chatContext = document.querySelector("#chat-context");
let chatTrigger = chatOpen;
let chatRequest;
window.addEventListener("pagehide", () => chatRequest?.abort());

function openChat(trigger) {
  chatTrigger = trigger;
  if (!chatPanel.open) chatPanel.show();
  chatOpen.setAttribute("aria-expanded", "true");
  chatDraft.focus();
}

chatOpen.onclick = () => chatPanel.open ? chatPanel.close() : openChat(chatOpen);
document.querySelector("#chat-close").onclick = () => chatPanel.close();
chatPanel.onkeydown = (event) => {
  if (event.key === "Escape") chatPanel.close();
};
chatPanel.onclose = () => {
  chatRequest?.abort();
  chatOpen.setAttribute("aria-expanded", "false");
  (chatTrigger.isConnected ? chatTrigger : chatOpen).focus();
};

function appendChatDraft(text) {
  if (chatSend.disabled) return;
  const draft = [chatDraft.value, text].filter(Boolean).join("\n\n");
  if (draft.length > chatDraft.maxLength) {
    chatStatus.textContent = "This would exceed the message limit. Shorten the draft or selection.";
    return;
  }
  chatStatus.textContent = "";
  chatDraft.value = draft;
  chatDraft.focus();
  chatDraft.setSelectionRange(draft.length, draft.length);
}

chatAttach.onclick = () => {
  const text = panel.hidden ? "" : terminal?.getSelection();
  if (text) appendChatDraft(text);
  else chatStatus.textContent = "Select text in the open terminal first.";
};

// Model output is untrusted. Escape embedded HTML and never load images from replies.
const replyMarkdown = window.markdownit?.({ html: false }).disable("image");

function renderAIReply(content) {
  const body = document.createElement("div");
  body.className = "ai-markdown";
  if (replyMarkdown) body.innerHTML = replyMarkdown.render(content);
  else body.textContent = content;
  return body;
}

function showChatMessage(role, content, truncated = false) {
  const entry = document.createElement("div");
  entry.className = "chat-message " + role;
  const label = document.createElement("strong");
  label.textContent = role === "user" ? "You" : "Local AI";
  const body = role === "assistant" ? renderAIReply(content) : document.createElement("p");
  if (role === "user") body.textContent = content;
  entry.append(label, body);
  if (truncated) {
    const note = document.createElement("small");
    note.textContent = "Reply cut short. Ask the model to continue.";
    entry.append(note);
  }
  chatContext.hidden = chatHistory.length <= historyLimit;
  chatLog.append(entry);
  chatLog.scrollTop = chatLog.scrollHeight;
  return entry;
}

function continueFromHint(context, answer, truncated) {
  if (chatHistory.at(-1) === answer) return;
  chatHistory.push({ role: "user", content: context }, answer);
  showChatMessage("user", context);
  showChatMessage("assistant", answer.content, truncated);
}

chatDraft.onkeydown = (event) => {
  if (event.key === "Enter" && !event.shiftKey && !event.isComposing && event.keyCode !== 229) {
    event.preventDefault();
    chatForm.requestSubmit();
  }
};

chatForm.onsubmit = async (event) => {
  event.preventDefault();
  const content = chatDraft.value;
  if (!content.trim() || chatSend.disabled) return;
  const question = { role: "user", content };
  const entry = showChatMessage("user", content);
  chatSend.disabled = chatAttach.disabled = true;
  chatDraft.readOnly = true;
  chatStatus.textContent = "Thinking locally…";
  chatDraft.value = "";
  chatRequest = new AbortController();
  try {
    const data = await fetchJSON(path + "/chat", {
      method: "POST", signal: chatRequest.signal,
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ messages: [...chatHistory.slice(-historyLimit), question] }),
    });
    chatHistory.push(question, { role: "assistant", content: data.reply });
    showChatMessage("assistant", data.reply, data.truncated);
    chatStatus.textContent = "";
  } catch (error) {
    entry.remove();
    chatDraft.value = content;
    chatStatus.textContent = chatRequest.signal.aborted ? "Generation cancelled." : error.message;
  } finally {
    chatRequest = null;
    chatSend.disabled = chatAttach.disabled = false;
    chatDraft.readOnly = false;
  }
};
