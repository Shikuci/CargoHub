(() => {
  const widget = document.getElementById("messengerWidget");
  if (!widget) return;

  const panel = document.getElementById("messengerPanel");
  const toggle = document.getElementById("messengerToggle");
  const close = document.getElementById("messengerClose");
  const back = document.getElementById("messengerBack");
  const listView = document.getElementById("messengerListView");
  const threadView = document.getElementById("messengerThreadView");
  const conversationList = document.getElementById("messengerConversationList");
  const listError = document.getElementById("messengerListError");
  const threadError = document.getElementById("messengerThreadError");
  const threadMessages = document.getElementById("messengerThreadMessages");
  const companySelect = document.getElementById("messengerCompanySelect");
  const startChat = document.getElementById("messengerStartChat");
  const newChat = document.getElementById("messengerNewChat");
  const browseLink = document.getElementById("messengerBrowseLink");
  const messageForm = document.getElementById("messengerMessageForm");
  const messageBody = document.getElementById("messengerMessageBody");
  const unreadBadge = document.getElementById("messengerUnread");
  const headerTitle = document.getElementById("messengerHeaderTitle");
  const headerSubtitle = document.getElementById("messengerHeaderSubtitle");

  let activeConversationId = null;
  let pollTimer = null;
  let hasCompanies = false;
  let canStartChats = false;
  const csrfToken = messageForm.querySelector("[name=csrfmiddlewaretoken]")?.value || "";

  async function requestJson(url, options = {}) {
    const response = await fetch(url, {
      credentials: "same-origin",
      headers: { Accept: "application/json", ...(options.headers || {}) },
      ...options,
    });
    let data;
    try {
      data = await response.json();
    } catch {
      data = {};
    }
    if (!response.ok) throw new Error(data.error || "Хүсэлтийг гүйцэтгэж чадсангүй.");
    return data;
  }

  function showError(element, message) {
    element.textContent = message;
    element.hidden = !message;
  }

  function makeAvatar(person, className = "messenger-avatar") {
    const avatar = document.createElement("span");
    avatar.className = className;
    if (person.avatar) {
      const image = document.createElement("img");
      image.src = person.avatar;
      image.alt = "";
      avatar.append(image);
    } else {
      avatar.textContent = person.initial || person.title?.slice(0, 1) || "C";
    }
    return avatar;
  }

  function renderCompanies(companies, canStart) {
    companySelect.replaceChildren(new Option("Карго компани сонгох", ""));
    companies.forEach((company) => companySelect.add(new Option(company.name, company.id)));
    hasCompanies = companies.length > 0;
    canStartChats = canStart;
    newChat.hidden = !canStart;
    companySelect.disabled = companies.length === 0;
    browseLink.hidden = companies.length > 0 || !canStart;
    startChat.disabled = true;
  }

  function renderConversationList(conversations) {
    conversationList.replaceChildren();
    if (!conversations.length) {
      const empty = document.createElement("div");
      empty.className = "messenger-empty-state";
      const icon = document.createElement("span");
      icon.className = "messenger-empty-icon";
      icon.setAttribute("aria-hidden", "true");
      icon.textContent = "✦";
      const title = document.createElement("strong");
      title.textContent = "Чат одоогоор алга";
      const hint = document.createElement("span");
      hint.textContent = hasCompanies
        ? "Дээрээс карго компаниа сонгож шинэ чат эхлүүлээрэй."
        : canStartChats
          ? "Карго компанитай холбогдсоныхоо дараа эндээс чат нээгээрэй."
          : "Хэрэглэгчдээс ирсэн харилцан яриа энд харагдана.";
      empty.append(icon, title, hint);
      if (!newChat.hidden && !hasCompanies) {
        const browse = document.createElement("a");
        browse.href = widget.dataset.directoryUrl;
        browse.className = "messenger-empty-link";
        browse.textContent = "Карго компаниуд үзэх";
        empty.append(browse);
      }
      conversationList.append(empty);
      return;
    }

    conversations.forEach((conversation) => {
      const item = document.createElement("button");
      item.type = "button";
      item.className = "messenger-conversation-item";
      item.addEventListener("click", () => openConversation(conversation));

      const avatar = makeAvatar(conversation);
      const copy = document.createElement("span");
      copy.className = "messenger-conversation-copy";
      const title = document.createElement("strong");
      title.textContent = conversation.title;
      const preview = document.createElement("span");
      preview.className = "messenger-conversation-preview";
      preview.textContent = conversation.preview;
      const meta = document.createElement("span");
      meta.className = "messenger-conversation-meta";
      const subtitle = document.createElement("span");
      subtitle.textContent = conversation.subtitle;
      const date = document.createElement("time");
      date.textContent = formatDate(conversation.updated);
      meta.append(subtitle, date);
      copy.append(title, preview, meta);
      item.append(avatar, copy);
      if (conversation.unread) {
        const unread = document.createElement("span");
        unread.className = "messenger-item-unread";
        unread.textContent = conversation.unread > 9 ? "9+" : String(conversation.unread);
        item.append(unread);
      }
      conversationList.append(item);
    });
  }

  function formatDate(value) {
    if (!value) return "";
    const date = new Date(value);
    if (Number.isNaN(date.getTime())) return "";
    return new Intl.DateTimeFormat("mn-MN", { month: "2-digit", day: "2-digit" }).format(date);
  }

  function setUnread(count) {
    unreadBadge.hidden = !count;
    unreadBadge.textContent = count > 9 ? "9+" : String(count);
    toggle.classList.toggle("has-unread", Boolean(count));
  }

  async function loadList() {
    showError(listError, "");
    try {
      const data = await requestJson(widget.dataset.listUrl);
      renderCompanies(data.companies || [], data.can_start);
      renderConversationList(data.conversations || []);
      setUnread(data.unread_count || 0);
    } catch (error) {
      showError(listError, error.message);
      conversationList.replaceChildren();
    }
  }

  function setHeader(person) {
    const current = document.getElementById("messengerHeaderMark");
    current.replaceWith(makeAvatar(person, "messenger-header-avatar"));
    const replacement = document.querySelector(".messenger-header-avatar");
    replacement.id = "messengerHeaderMark";
    headerTitle.textContent = person.title || "Мессеж";
    headerSubtitle.textContent = person.subtitle || "CargoHub · Шууд чат";
  }

  function resetHeader() {
    const current = document.getElementById("messengerHeaderMark");
    const mark = document.createElement("span");
    mark.className = "messenger-header-mark";
    mark.id = "messengerHeaderMark";
    mark.setAttribute("aria-hidden", "true");
    mark.textContent = "CH";
    current.replaceWith(mark);
    headerTitle.textContent = "Мессеж";
    headerSubtitle.textContent = "Карго компаниудтай холбогдох";
  }

  function appendMessage(message) {
    const bubble = document.createElement("article");
    bubble.className = `messenger-bubble${message.mine ? " mine" : ""}`;
    const body = document.createElement("div");
    body.className = "messenger-bubble-body";
    body.textContent = message.body;
    const time = document.createElement("time");
    time.textContent = message.created || "";
    bubble.append(body, time);
    threadMessages.append(bubble);
  }

  function renderMessages(messages) {
    threadMessages.replaceChildren();
    if (!messages.length) {
      const empty = document.createElement("div");
      empty.className = "messenger-thread-empty";
      empty.innerHTML = "<span aria-hidden=\"true\">✦</span><strong>Чатаа эхлүүлээрэй</strong><small>Таны илгээсэн зурвас энд харагдана.</small>";
      threadMessages.append(empty);
      return;
    }
    messages.forEach(appendMessage);
  }

  function scrollToBottom() {
    threadMessages.scrollTop = threadMessages.scrollHeight;
  }

  async function refreshThread({ scroll = false } = {}) {
    if (!activeConversationId) return;
    const wasNearBottom = threadMessages.scrollHeight - threadMessages.scrollTop - threadMessages.clientHeight < 80;
    try {
      const url = widget.dataset.threadUrl.replace(/0\/$/, `${activeConversationId}/`);
      const data = await requestJson(url);
      if (activeConversationId === data.conversation.id) {
        renderMessages(data.messages || []);
        if (scroll || wasNearBottom) scrollToBottom();
      }
    } catch (error) {
      showError(threadError, error.message);
    }
  }

  function startPolling() {
    window.clearInterval(pollTimer);
    pollTimer = window.setInterval(() => refreshThread(), 10000);
  }

  function showThreadView(person) {
    listView.hidden = true;
    threadView.hidden = false;
    back.hidden = false;
    setHeader(person);
    showError(threadError, "");
  }

  async function openConversation(conversation) {
    activeConversationId = conversation.id;
    showThreadView(conversation);
    threadMessages.innerHTML = '<div class="messenger-loading">Харилцан яриаг нээж байна…</div>';
    await refreshThread({ scroll: true });
    startPolling();
    messageBody.focus();
  }

  async function startCompanyChat() {
    const companyId = companySelect.value;
    if (!companyId) return;
    startChat.disabled = true;
    showError(listError, "");
    try {
      const data = await requestJson(widget.dataset.startUrl, {
        method: "POST",
        headers: { "Content-Type": "application/x-www-form-urlencoded", "X-CSRFToken": csrfToken },
        body: new URLSearchParams({ company_id: companyId }),
      });
      await openConversation(data.conversation);
    } catch (error) {
      showError(listError, error.message);
    } finally {
      startChat.disabled = !companySelect.value;
    }
  }

  async function sendMessage(event) {
    event.preventDefault();
    const body = messageBody.value.trim();
    if (!body || !activeConversationId) return;
    const sendButton = messageForm.querySelector("button[type=submit]");
    sendButton.disabled = true;
    showError(threadError, "");
    try {
      const url = widget.dataset.sendUrl.replace("/0/send/", `/${activeConversationId}/send/`);
      const data = await requestJson(url, {
        method: "POST",
        headers: { "Content-Type": "application/x-www-form-urlencoded", "X-CSRFToken": csrfToken },
        body: new URLSearchParams({ body }),
      });
      const empty = threadMessages.querySelector(".messenger-thread-empty");
      if (empty) empty.remove();
      appendMessage(data.message);
      messageBody.value = "";
      messageBody.style.height = "auto";
      scrollToBottom();
    } catch (error) {
      showError(threadError, error.message);
    } finally {
      sendButton.disabled = false;
      messageBody.focus();
    }
  }

  function showListView() {
    activeConversationId = null;
    window.clearInterval(pollTimer);
    threadView.hidden = true;
    listView.hidden = false;
    back.hidden = true;
    resetHeader();
    loadList();
  }

  function setPanelOpen(isOpen) {
    panel.hidden = !isOpen;
    toggle.setAttribute("aria-expanded", String(isOpen));
    toggle.classList.toggle("is-open", isOpen);
    if (!isOpen) {
      window.clearInterval(pollTimer);
      activeConversationId = null;
      threadView.hidden = true;
      listView.hidden = false;
      back.hidden = true;
      resetHeader();
    } else {
      loadList();
    }
  }

  toggle.addEventListener("click", () => setPanelOpen(panel.hidden));
  close.addEventListener("click", () => setPanelOpen(false));
  back.addEventListener("click", showListView);
  companySelect.addEventListener("change", () => { startChat.disabled = !companySelect.value; });
  startChat.addEventListener("click", startCompanyChat);
  messageForm.addEventListener("submit", sendMessage);
  messageBody.addEventListener("input", () => {
    messageBody.style.height = "auto";
    messageBody.style.height = `${Math.min(messageBody.scrollHeight, 116)}px`;
  });
  messageBody.addEventListener("keydown", (event) => {
    if (event.key === "Enter" && !event.shiftKey) {
      event.preventDefault();
      messageForm.requestSubmit();
    }
  });
  document.addEventListener("keydown", (event) => {
    if (event.key === "Escape" && !panel.hidden) setPanelOpen(false);
  });
  loadList();
})();
