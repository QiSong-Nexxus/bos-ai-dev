const state = {
  conversationId: null,
  attachments: [],
  visibleObjects: [],
  selectedObjectId: null,
  latestDraft: null,
  eventCount: 0,
  busy: false,
};

const elements = {
  messages: document.querySelector("#messages"),
  composer: document.querySelector("#composer"),
  input: document.querySelector("#messageInput"),
  send: document.querySelector("#sendButton"),
  attach: document.querySelector("#attachButton"),
  file: document.querySelector("#fileInput"),
  attachmentList: document.querySelector("#attachmentList"),
  connection: document.querySelector("#connectionStatus"),
  model: document.querySelector("#modelName"),
  newChat: document.querySelector("#newChatButton"),
  emptyReview: document.querySelector("#emptyReview"),
  draftReview: document.querySelector("#draftReview"),
  draftResidentsSection: document.querySelector("#draftResidentsSection"),
  draftResidents: document.querySelector("#draftResidents"),
  draftJson: document.querySelector("#draftJson"),
  draftStatus: document.querySelector("#draftStatus"),
  draftTypeLabel: document.querySelector("#draftTypeLabel"),
  serviceRequestDraft: document.querySelector("#serviceRequestDraft"),
  invoiceDraft: document.querySelector("#invoiceDraft"),
  invoiceIssues: document.querySelector("#invoiceIssues"),
  invoiceEntries: document.querySelector("#invoiceEntries"),
  eventCount: document.querySelector("#eventCount"),
  debug: document.querySelector("#debugOutput"),
  taskStatus: document.querySelector("#taskStatus, #scopeDecision"),
  toast: document.querySelector("#toast"),
};

function escapeHtml(value) {
  const node = document.createElement("div");
  node.textContent = value ?? "";
  return node.innerHTML;
}

function timestamp() {
  return new Intl.DateTimeFormat([], { hour: "numeric", minute: "2-digit" }).format(new Date());
}

function addMessage(role, text, options = {}) {
  const article = document.createElement("article");
  article.className = `message ${role}${options.error ? " error" : ""}${options.thinking ? " thinking" : ""}`;
  if (options.id) article.id = options.id;
  const label = role === "user" ? "You" : "BuildingOS Agent";
  const avatar = role === "user" ? "Y" : "B";
  const content = options.thinking
    ? `Classifying and preparing a response <span class="thinking-dots"><i></i><i></i><i></i></span>`
    : escapeHtml(text);
  article.innerHTML = `<div class="avatar">${avatar}</div><div class="message-body"><div class="message-meta"><strong>${label}</strong><span>${timestamp()}</span></div><p>${content}</p></div>`;
  elements.messages.append(article);
  elements.messages.scrollTop = elements.messages.scrollHeight;
  return article;
}

function resizeInput() {
  elements.input.style.height = "auto";
  elements.input.style.height = `${Math.min(elements.input.scrollHeight, 144)}px`;
}

function showToast(message) {
  elements.toast.textContent = message;
  elements.toast.classList.add("show");
  clearTimeout(showToast.timer);
  showToast.timer = setTimeout(() => elements.toast.classList.remove("show"), 2200);
}

function formatBytes(bytes) {
  return bytes >= 1024 * 1024 ? `${(bytes / 1024 / 1024).toFixed(1)} MB` : `${Math.ceil(bytes / 1024)} KB`;
}

function renderAttachments() {
  elements.attachmentList.innerHTML = "";
  state.attachments.forEach((attachment, index) => {
    const chip = document.createElement("div");
    chip.className = "attachment-chip";
    chip.innerHTML = `<strong>${escapeHtml(attachment.file.name)}</strong><span>${formatBytes(attachment.file.size)}</span><button type="button" aria-label="Remove ${escapeHtml(attachment.file.name)}">×</button>`;
    chip.querySelector("button").addEventListener("click", () => {
      state.attachments.splice(index, 1);
      renderAttachments();
    });
    elements.attachmentList.append(chip);
  });
}

function addFiles(files) {
  const accepted = ["application/pdf", "image/jpeg", "image/png", "image/webp", "image/gif"];
  for (const file of files) {
    if (!accepted.includes(file.type)) {
      showToast(`${file.name} is not a supported file.`);
      continue;
    }
    if (file.size > 20 * 1024 * 1024) {
      showToast(`${file.name} is larger than 20 MB.`);
      continue;
    }
    if (state.attachments.length >= 6) {
      showToast("You can attach up to 6 files.");
      break;
    }
    state.attachments.push({ file });
  }
  renderAttachments();
}

function fileToBase64(file) {
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => resolve(String(reader.result).split(",", 2)[1]);
    reader.onerror = () => reject(new Error(`Could not read ${file.name}.`));
    reader.readAsDataURL(file);
  });
}

function humanize(value) {
  if (!value) return "—";
  return String(value).replaceAll("_", " ").replace(/\b\w/g, (letter) => letter.toUpperCase());
}

function money(value) {
  if (value === null || value === undefined || value === "") return "—";
  const number = Number(value);
  if (!Number.isFinite(number)) return String(value);
  return new Intl.NumberFormat("en-CA", { style: "currency", currency: "CAD" }).format(number);
}

function textList(values) {
  return values.filter((value) => value !== null && value !== undefined && String(value).trim()).join(" · ") || "—";
}

function ensureResidentElements() {
  if (elements.draftResidentsSection && elements.draftResidents) return true;
  const draftFields = document.querySelector(".draft-fields");
  if (!draftFields) return false;

  const section = document.createElement("section");
  const heading = document.createElement("h4");
  const list = document.createElement("ul");
  section.className = "draft-residents";
  section.id = "draftResidentsSection";
  section.setAttribute("aria-labelledby", "draftResidentsHeading");
  heading.id = "draftResidentsHeading";
  heading.textContent = "Residents";
  list.id = "draftResidents";
  section.append(heading, list);
  draftFields.before(section);
  elements.draftResidentsSection = section;
  elements.draftResidents = list;
  return true;
}

function renderResidents(units) {
  if (!ensureResidentElements()) return;
  const seen = new Set();
  const residents = [];
  for (const unit of units) {
    for (const resident of unit.residents || []) {
      if (!resident || typeof resident !== "object") continue;
      const key = resident.id || resident.email || `${unit.id || unit.number}:${resident.name || ""}`;
      if (!key || seen.has(key)) continue;
      seen.add(key);
      residents.push({ ...resident, unit: unit.display_name || unit.number || "" });
    }
  }

  elements.draftResidents.replaceChildren();
  elements.draftResidentsSection.hidden = residents.length === 0;
  for (const resident of residents) {
    const item = document.createElement("li");
    const heading = document.createElement("div");
    const name = document.createElement("strong");
    const context = document.createElement("span");
    const email = document.createElement("p");
    name.textContent = resident.name || "Unnamed resident";
    context.textContent = [humanize(resident.role), resident.unit].filter((value) => value && value !== "—").join(" · ");
    email.textContent = resident.email || "No email address";
    heading.append(name, context);
    item.append(heading, email);
    elements.draftResidents.append(item);
  }
}

function renderServiceRequestDraft(draft) {
  const fields = draft.fields || {};
  const location = fields.location || {};
  const building = location.building || {};
  const units = location.units || [];
  elements.serviceRequestDraft.hidden = false;
  elements.invoiceDraft.hidden = true;
  elements.draftTypeLabel.textContent = "Service Request";
  elements.draftStatus.classList.remove("warning");
  elements.draftStatus.innerHTML = "<i></i> Ready for review";
  document.querySelector("#draftTitle").textContent = fields.title || "Untitled request";
  document.querySelector("#draftDetails").textContent = fields.description || "—";
  document.querySelector("#draftType").textContent = humanize(fields.category);
  document.querySelector("#draftArea").textContent = humanize(fields.issueArea);
  document.querySelector("#draftBuilding").textContent = building.display_name || "—";
  document.querySelector("#draftLocation").textContent = units.length ? units.map((unit) => unit.display_name || unit.number).join(", ") : humanize(location.kind);
  renderResidents(units);
}

function renderInvoiceDraft(draft) {
  const fields = draft.fields || {};
  const review = draft.review || {};
  const reported = review.reported || {};
  const computed = review.computed || {};
  const vendor = fields.vendor || {};
  const contact = vendor.contact || {};
  const contactInfo = vendor.contactInfo || {};
  const period = fields.expensePeriod || {};
  const memos = fields.memos || {};
  const issues = review.issues || [];

  elements.serviceRequestDraft.hidden = true;
  elements.invoiceDraft.hidden = false;
  elements.draftTypeLabel.textContent = "Invoice";
  elements.draftStatus.classList.toggle("warning", review.status === "needs_attention");
  elements.draftStatus.innerHTML = review.status === "needs_attention"
    ? "<i></i> Needs attention"
    : "<i></i> Ready for review";
  document.querySelector("#draftTitle").textContent = fields.subject || "Untitled invoice";
  document.querySelector("#invoiceNumber").textContent = fields.refNumber || "—";
  document.querySelector("#invoiceVendor").textContent = vendor.name || "—";
  document.querySelector("#invoiceVendorContact").textContent = textList([
    contact.name,
    contact.email,
    contact.phone,
    contactInfo.street1,
    contactInfo.city,
    contactInfo.province,
    contactInfo.postalCode,
  ]);
  document.querySelector("#invoiceDueDate").textContent = fields.paymentDueDate || "—";
  document.querySelector("#invoiceExpensePeriod").textContent = textList([
    humanize(period.type),
    period.fromDate,
    period.toDate,
  ]);
  document.querySelector("#invoiceSource").textContent = draft.source?.file_name || "—";
  document.querySelector("#invoiceSubtotal").textContent = money(computed.subtotal);
  document.querySelector("#invoiceDiscount").textContent = money(computed.discountAmount);
  document.querySelector("#invoiceTax").textContent = money(reported.hstTaxes);
  document.querySelector("#invoiceTotal").textContent = money(reported.totalAmount);
  document.querySelector("#invoiceGlAccount").textContent = fields.glAccount || "—";
  document.querySelector("#invoiceParser").textContent = humanize(draft.source?.parser);
  document.querySelector("#invoiceMemos").textContent = textList([
    memos.vendor,
    memos.managementCompany,
    memos.propertyManager,
  ]);

  elements.invoiceIssues.replaceChildren();
  elements.invoiceIssues.hidden = issues.length === 0;
  for (const issue of issues) {
    const item = document.createElement("li");
    item.textContent = issue.message || humanize(issue.code);
    elements.invoiceIssues.append(item);
  }

  elements.invoiceEntries.replaceChildren();
  for (const entry of fields.entries || []) {
    const row = document.createElement("tr");
    const values = [
      entry.name || "—",
      entry.quantity ?? "—",
      money(entry.price),
      money(entry.incrementalAdjustment),
      money(Number(entry.price || 0) * Number(entry.quantity || 0) + Number(entry.incrementalAdjustment || 0)),
    ];
    for (const value of values) {
      const cell = document.createElement("td");
      cell.textContent = value;
      row.append(cell);
    }
    elements.invoiceEntries.append(row);
  }
}

function renderDraft(draft) {
  state.latestDraft = draft;
  state.selectedObjectId = draft.object_id;
  const descriptor = {
    object_id: draft.object_id,
    object_type: draft.object_type,
    lifecycle: draft.lifecycle,
    version: draft.version,
  };
  const existingIndex = state.visibleObjects.findIndex((item) => item.object_id === draft.object_id);
  if (existingIndex >= 0) state.visibleObjects[existingIndex] = descriptor;
  else state.visibleObjects.push(descriptor);

  if (draft.object_type === "invoice") renderInvoiceDraft(draft);
  else renderServiceRequestDraft(draft);
  document.querySelector("#draftId").textContent = draft.object_id || "Draft";
  document.querySelector("#draftVersion").textContent = `v${draft.version || 1}`;
  elements.emptyReview.hidden = true;
  elements.draftReview.hidden = false;
  if (elements.draftJson) {
    elements.draftJson.textContent = JSON.stringify(draft, null, 2);
  }
}

async function getDraft(draftId) {
  const response = await fetch(`/api/drafts/${encodeURIComponent(draftId)}`, {
    headers: { "Accept": "application/json" },
  });
  const result = await response.json().catch(() => ({ error: "The server returned an unreadable draft." }));
  if (!response.ok) throw new Error(result.error || "The draft could not be loaded.");
  return result.draft;
}

async function handleEvents(events) {
  for (const event of events) {
    state.eventCount += 1;
    if (event.type === "upsert_draft" && event.draft?.object_id) {
      renderDraft(await getDraft(event.draft.object_id));
    }
  }
  elements.eventCount.textContent = state.eventCount;
}

async function sendMessage(forcedMessage) {
  if (state.busy) return;
  const message = (forcedMessage ?? elements.input.value).trim();
  if (!message && state.attachments.length === 0) return;
  state.busy = true;
  elements.send.disabled = true;

  const queued = [...state.attachments];
  const displayText = message || `Review ${queued.length} attached file${queued.length === 1 ? "" : "s"}.`;
  addMessage("user", displayText);
  elements.input.value = "";
  state.attachments = [];
  renderAttachments();
  resizeInput();
  const thinking = addMessage("assistant", "", { thinking: true, id: "thinking-message" });

  try {
    const attachments = await Promise.all(queued.map(async ({ file }) => ({
      name: file.name,
      type: file.type,
      data: await fileToBase64(file),
    })));
    const response = await fetch("/api/chat", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        conversation_id: state.conversationId,
        message,
        attachments,
        visible_objects: state.visibleObjects,
        selected_object_id: state.selectedObjectId,
      }),
    });
    const result = await response.json().catch(() => ({ error: "The server returned an unreadable response." }));
    thinking.remove();
    if (!response.ok) throw new Error(result.error || "The agent request failed.");
    state.conversationId = result.conversation_id;
    addMessage("assistant", result.message || "The run completed without a text response.");
    await handleEvents(result.ui_events || []);
    if (elements.taskStatus) {
      elements.taskStatus.textContent = result.debug?.active_task?.status || "No active task";
    }
    elements.debug.textContent = JSON.stringify({ ui_events: result.ui_events, ...result.debug }, null, 2);
  } catch (error) {
    thinking.remove();
    addMessage("assistant", error.message || "The request failed.", { error: true });
  } finally {
    state.busy = false;
    elements.send.disabled = false;
    elements.input.focus();
  }
}

function resetConversation() {
  state.conversationId = null;
  state.attachments = [];
  state.visibleObjects = [];
  state.selectedObjectId = null;
  state.latestDraft = null;
  state.eventCount = 0;
  elements.eventCount.textContent = "0";
  elements.draftReview.hidden = true;
  elements.emptyReview.hidden = false;
  elements.debug.textContent = "Send a message to inspect agent state and UI events.";
  if (elements.taskStatus) elements.taskStatus.textContent = "No run yet";
  elements.messages.querySelectorAll(".message:not(.welcome-message)").forEach((message) => message.remove());
  renderAttachments();
  showToast("Started a new conversation");
}

async function loadConfig() {
  try {
    const response = await fetch("/api/config");
    if (!response.ok) throw new Error();
    const config = await response.json();
    elements.model.textContent = config.model;
    elements.model.title = `Main: ${config.model}`;
    elements.connection.className = "status online";
    elements.connection.innerHTML = "<span></span> Local agent ready";
  } catch {
    elements.model.textContent = "Agent unavailable";
    elements.connection.className = "status error";
    elements.connection.innerHTML = "<span></span> Disconnected";
  }
}

elements.composer.addEventListener("submit", (event) => { event.preventDefault(); sendMessage(); });
elements.input.addEventListener("input", resizeInput);
elements.input.addEventListener("keydown", (event) => {
  if (event.key === "Enter" && (event.metaKey || event.ctrlKey)) {
    event.preventDefault();
    sendMessage();
  }
});
elements.attach.addEventListener("click", () => elements.file.click());
elements.file.addEventListener("change", () => { addFiles(elements.file.files); elements.file.value = ""; });
elements.newChat.addEventListener("click", resetConversation);
document.querySelector("#copyDraftButton").addEventListener("click", async () => {
  if (!state.latestDraft) return;
  await navigator.clipboard.writeText(JSON.stringify(state.latestDraft, null, 2));
  showToast("Draft JSON copied");
});

loadConfig();
resizeInput();
