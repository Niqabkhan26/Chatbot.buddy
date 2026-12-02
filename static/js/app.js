/**
 * Buddy frontend controller (Phase 1 & Phase 2).
 */
(() => {
  const api = window.BuddyAPI;
  const md = window.BuddyMarkdown;

  const THEME_MODES = ["system", "light", "dark"];
  const isTouchDevice = () => window.matchMedia("(pointer: coarse)").matches;

  const state = {
    chats: [],
    activeChatId: null,
    messages: [],
    settings: { system_prompt: "", model: "", temperature: 0.7 },
    defaultSystemPrompt: "",
    models: [],
    isStreaming: false,
    abortController: null,
    autoScroll: true,
    searchQuery: "",
    renamingChatId: null,
    editingLastUser: false,
    lastErrorAction: null,
    theme: localStorage.getItem("buddy_theme") || "system",
    pendingAttachments: [],
    uploadingCount: 0,
    useWebSearch: localStorage.getItem("buddy_web_search") !== "false",
    autoSpeak: localStorage.getItem("buddy_auto_speak") === "true",
    voiceLang: localStorage.getItem("buddy_voice_lang") || "en-US",
    memories: [],
    editingMemoryId: null,
  };

  // DOM helpers
  const $ = (id) => document.getElementById(id);

  const els = {
    loginScreen: $("login-screen"),
    loginForm: $("login-form"),
    loginPassword: $("login-password"),
    togglePassword: $("toggle-password"),
    loginError: $("login-error"),
    loginSubmit: $("login-submit"),

    appShell: $("app-shell"),
    sidebar: $("sidebar"),
    drawerBackdrop: $("drawer-backdrop"),
    menuBtn: $("menu-btn"),
    newChatBtn: $("new-chat-btn"),
    mobileNewChatBtn: $("mobile-new-chat-btn"),
    chatSearch: $("chat-search"),
    chatList: $("chat-list"),
    installAppBtn: $("install-app-btn"),
    themeToggleBtn: $("theme-toggle-btn"),
    themeIcon: $("theme-icon"),
    themeLabel: $("theme-label"),
    memoriesBtn: $("memories-btn"),
    settingsBtn: $("settings-btn"),
    logoutBtn: $("logout-btn"),

    activeChatTitle: $("active-chat-title"),
    activeModelBadge: $("active-model-badge"),
    exportBtn: $("export-btn"),
    exportMenu: $("export-menu"),
    exportMdBtn: $("export-md-btn"),
    exportPdfBtn: $("export-pdf-btn"),
    offlineBanner: $("offline-banner"),
    messagesViewport: $("messages-viewport"),
    emptyState: $("empty-state"),
    messagesList: $("messages-list"),
    jumpLatestBtn: $("jump-latest-btn"),

    composerWrap: $("composer-wrap"),
    pendingAttachments: $("pending-attachments"),
    composerForm: $("composer-form"),
    fileInput: $("file-input"),
    attachBtn: $("attach-btn"),
    messageInput: $("message-input"),
    webSearchBtn: $("web-search-btn"),
    micBtn: $("mic-btn"),
    sendBtn: $("send-btn"),
    stopBtn: $("stop-btn"),

    settingsModal: $("settings-modal"),
    settingsForm: $("settings-form"),
    settingModel: $("setting-model"),
    settingTemperature: $("setting-temperature"),
    temperatureValue: $("temperature-value"),
    settingSystemPrompt: $("setting-system-prompt"),
    resetPromptBtn: $("reset-prompt-btn"),
    settingAutoSpeak: $("setting-auto-speak"),
    settingVoiceLang: $("setting-voice-lang"),
    settingsFeedback: $("settings-feedback"),

    renameModal: $("rename-modal"),
    renameForm: $("rename-form"),
    renameInput: $("rename-input"),

    memoriesModal: $("memories-modal"),
    memoryAddForm: $("memory-add-form"),
    memoryCategory: $("memory-category"),
    memoryFactInput: $("memory-fact-input"),
    memoriesList: $("memories-list"),

    imageModal: $("image-modal"),
    imageModalImg: $("image-modal-img"),
  };

  // --- Theme Management ---
  const systemDarkQuery = window.matchMedia("(prefers-color-scheme: dark)");

  function applyTheme(mode) {
    state.theme = THEME_MODES.includes(mode) ? mode : "system";
    localStorage.setItem("buddy_theme", state.theme);

    const resolved =
      state.theme === "system" ? (systemDarkQuery.matches ? "dark" : "light") : state.theme;
    document.documentElement.setAttribute("data-resolved-theme", resolved);

    const themeMeta = document.querySelector('meta[name="theme-color"]');
    if (themeMeta) {
      themeMeta.setAttribute("content", resolved === "dark" ? "#171a23" : "#ffffff");
    }

    const hljsLight = $("hljs-light");
    const hljsDark = $("hljs-dark");
    if (hljsLight && hljsDark) {
      hljsLight.disabled = resolved === "dark";
      hljsDark.disabled = resolved !== "dark";
    }

    const labelMap = { system: "Theme: Auto", light: "Theme: Light", dark: "Theme: Dark" };
    const iconMap = {
      system: "◐",
      light: "☀",
      dark: "☾",
    };
    els.themeLabel.textContent = labelMap[state.theme];
    els.themeIcon.textContent = iconMap[state.theme];
  }

  systemDarkQuery.addEventListener("change", () => {
    if (state.theme === "system") applyTheme("system");
  });

  // --- Drawer & Modals ---
  function isMobileViewport() {
    return window.innerWidth < 900;
  }

  function openDrawer() {
    if (isMobileViewport()) {
      els.sidebar.classList.add("open");
      els.drawerBackdrop.classList.remove("hidden");
    } else {
      els.sidebar.classList.toggle("collapsed");
    }
  }

  function closeDrawer() {
    els.sidebar.classList.remove("open");
    els.drawerBackdrop.classList.add("hidden");
  }

  function showModal(modalEl) {
    modalEl.classList.remove("hidden");
  }

  function hideModal(modalEl) {
    modalEl.classList.add("hidden");
  }

  // --- Scroll Helpers ---
  function isNearBottom() {
    const vp = els.messagesViewport;
    return vp.scrollHeight - vp.scrollTop - vp.clientHeight < 90;
  }

  function scrollToBottom(force = false) {
    if (!force && !state.autoScroll) return;
    els.messagesViewport.scrollTop = els.messagesViewport.scrollHeight;
    els.jumpLatestBtn.classList.add("hidden");
  }

  // --- Auth Screens ---
  function showLoginScreen(message = "") {
    els.appShell.classList.add("hidden");
    els.loginScreen.classList.remove("hidden");
    if (message) {
      els.loginError.textContent = message;
      els.loginError.classList.remove("hidden");
    } else {
      els.loginError.classList.add("hidden");
    }
    setTimeout(() => els.loginPassword.focus(), 50);
  }

  async function enterApp() {
    els.loginScreen.classList.add("hidden");
    els.appShell.classList.remove("hidden");
    await Promise.all([loadSettingsAndModels(), loadChats()]);
    if (state.chats.length > 0 && !state.activeChatId) {
      await selectChat(state.chats[0].id);
    } else {
      renderMessages();
    }
  }

  // --- Data Loaders ---
  async function loadSettingsAndModels() {
    try {
      const [settingsResp, modelsResp] = await Promise.all([
        api.getSettings(),
        api.getModels().catch(() => ({ models: [] })),
      ]);
      state.settings = settingsResp.settings;
      state.defaultSystemPrompt = settingsResp.default_system_prompt;
      state.models = modelsResp.models || [];
      if (state.settings.model && !state.models.includes(state.settings.model)) {
        state.models.unshift(state.settings.model);
      }
      els.activeModelBadge.textContent = state.settings.model || "model";
    } catch (err) {
      if (err.status === 401) showLoginScreen();
    }
  }

  async function loadChats(query = state.searchQuery) {
    try {
      const data = await api.listChats(query);
      state.chats = data.chats || [];
      renderChatList();
    } catch (err) {
      if (err.status === 401) showLoginScreen();
    }
  }

  async function selectChat(chatId) {
    if (state.isStreaming) return;
    state.activeChatId = chatId;
    state.editingLastUser = false;
    state.lastErrorAction = null;
    closeDrawer();

    try {
      const data = await api.getChat(chatId);
      state.messages = data.messages || [];
      els.activeChatTitle.textContent = data.chat.title;
      els.activeChatTitle.setAttribute("dir", "auto");
      renderChatList();
      renderMessages();
      state.autoScroll = true;
      scrollToBottom(true);
    } catch (err) {
      if (err.status === 401) {
        showLoginScreen();
      } else {
        showStreamError(err.message || "Could not load chat.");
      }
    }
  }

  async function startNewChat() {
    if (state.isStreaming) return;
    state.activeChatId = null;
    state.messages = [];
    state.editingLastUser = false;
    state.lastErrorAction = null;
    els.activeChatTitle.textContent = "New Chat";
    renderChatList();
    renderMessages();
    closeDrawer();
    els.messageInput.focus();
  }

  // --- Render Sidebar Chats ---
  function renderChatList() {
    els.chatList.innerHTML = "";
    if (!state.chats.length) {
      const empty = document.createElement("div");
      empty.className = "chat-list-empty";
      empty.textContent = state.searchQuery ? "No matching chats." : "No chats yet.";
      els.chatList.appendChild(empty);
      return;
    }

    for (const chat of state.chats) {
      const item = document.createElement("div");
      item.className = `chat-item${chat.id === state.activeChatId ? " active" : ""}`;
      item.setAttribute("role", "button");
      item.setAttribute("tabindex", "0");

      const title = document.createElement("span");
      title.className = "chat-item-title";
      title.setAttribute("dir", "auto");
      title.textContent = chat.title;

      const actions = document.createElement("div");
      actions.className = "chat-item-actions";

      const renameBtn = document.createElement("button");
      renameBtn.type = "button";
      renameBtn.className = "icon-btn";
      renameBtn.title = "Rename chat";
      renameBtn.setAttribute("aria-label", "Rename chat");
      renameBtn.innerHTML = `<svg viewBox="0 0 24 24" width="15" height="15" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M12 20h9"/><path d="M16.5 3.5a2.1 2.1 0 0 1 3 3L7 19l-4 1 1-4Z"/></svg>`;
      renameBtn.addEventListener("click", (e) => {
        e.stopPropagation();
        state.renamingChatId = chat.id;
        els.renameInput.value = chat.title;
        showModal(els.renameModal);
        setTimeout(() => {
          els.renameInput.focus();
          els.renameInput.select();
        }, 30);
      });

      const deleteBtn = document.createElement("button");
      deleteBtn.type = "button";
      deleteBtn.className = "icon-btn";
      deleteBtn.title = "Delete chat";
      deleteBtn.setAttribute("aria-label", "Delete chat");
      deleteBtn.innerHTML = `<svg viewBox="0 0 24 24" width="15" height="15" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><polyline points="3 6 5 6 21 6"/><path d="M19 6v14a2 2 0 0 1-2 2H7a2 2 0 0 1-2-2V6m3 0V4a2 2 0 0 1 2-2h4a2 2 0 0 1 2 2v2"/></svg>`;
      deleteBtn.addEventListener("click", async (e) => {
        e.stopPropagation();
        if (!window.confirm(`Delete "${chat.title}"?`)) return;
        try {
          await api.deleteChat(chat.id);
          if (state.activeChatId === chat.id) {
            state.activeChatId = null;
            state.messages = [];
            els.activeChatTitle.textContent = "New Chat";
            renderMessages();
          }
          await loadChats();
        } catch (err) {
          if (err.status === 401) showLoginScreen();
        }
      });

      actions.append(renameBtn, deleteBtn);
      item.append(title, actions);
      item.addEventListener("click", () => selectChat(chat.id));
      item.addEventListener("keydown", (e) => {
        if (e.key === "Enter" || e.key === " ") {
          e.preventDefault();
          selectChat(chat.id);
        }
      });

      els.chatList.appendChild(item);
    }
  }

  // --- Render Messages ---
  function findLastIndex(arr, predicate) {
    for (let i = arr.length - 1; i >= 0; i--) {
      if (predicate(arr[i])) return i;
    }
    return -1;
  }

  function createCopyActionButton(rawContent) {
    const btn = document.createElement("button");
    btn.type = "button";
    btn.className = "msg-action-btn";
    btn.textContent = "Copy";
    btn.addEventListener("click", async () => {
      try {
        await navigator.clipboard.writeText(rawContent);
        btn.textContent = "Copied!";
        setTimeout(() => {
          btn.textContent = "Copy";
        }, 1500);
      } catch (_) {
        btn.textContent = "Failed";
      }
    });
    return btn;
  }

  // --- Speech Synthesis (Spoken Replies) ---
  let activeSpeechBtn = null;

  function stopSpeaking() {
    if ("speechSynthesis" in window) {
      window.speechSynthesis.cancel();
    }
    if (activeSpeechBtn) {
      activeSpeechBtn.textContent = "Speak";
      activeSpeechBtn = null;
    }
  }

  function stripMarkdownForSpeech(text) {
    return (text || "")
      .replace(/```[\s\S]*?```/g, " Code block omitted. ")
      .replace(/`([^`]+)`/g, "$1")
      .replace(/\[([^\]]+)\]\([^)]+\)/g, "$1")
      .replace(/[#*_~>$]/g, " ")
      .replace(/\s+/g, " ")
      .trim();
  }

  function speakText(rawText, triggerBtn = null) {
    if (!("speechSynthesis" in window)) return;
    const wasSame = triggerBtn && activeSpeechBtn === triggerBtn;
    stopSpeaking();
    if (wasSame) return;

    const clean = stripMarkdownForSpeech(rawText);
    if (!clean) return;

    const utter = new SpeechSynthesisUtterance(clean);
    const hasUrdu = /[\u0600-\u06FF]/.test(clean);
    utter.lang = hasUrdu ? "ur-PK" : state.voiceLang || "en-US";
    utter.onend = () => {
      if (activeSpeechBtn) activeSpeechBtn.textContent = "Speak";
      activeSpeechBtn = null;
    };
    utter.onerror = () => {
      if (activeSpeechBtn) activeSpeechBtn.textContent = "Speak";
      activeSpeechBtn = null;
    };

    if (triggerBtn) {
      triggerBtn.textContent = "Stop";
      activeSpeechBtn = triggerBtn;
    }
    window.speechSynthesis.speak(utter);
  }

  // --- Pending Attachments ---
  function renderPendingAttachments() {
    els.pendingAttachments.innerHTML = "";
    const hasItems = state.pendingAttachments.length > 0 || state.uploadingCount > 0;
    els.pendingAttachments.classList.toggle("hidden", !hasItems);

    for (const att of state.pendingAttachments) {
      const card = document.createElement("div");
      card.className = "pending-att-card";

      if (att.kind === "image" && att.url) {
        const img = document.createElement("img");
        img.src = att.url;
        img.alt = att.filename;
        card.appendChild(img);
      } else {
        const icon = document.createElement("span");
        icon.textContent = "📄";
        card.appendChild(icon);
      }

      const name = document.createElement("span");
      name.className = "pending-att-name";
      name.textContent = att.filename;
      card.appendChild(name);

      const removeBtn = document.createElement("button");
      removeBtn.type = "button";
      removeBtn.className = "pending-att-remove";
      removeBtn.setAttribute("aria-label", `Remove ${att.filename}`);
      removeBtn.textContent = "×";
      removeBtn.addEventListener("click", () => {
        state.pendingAttachments = state.pendingAttachments.filter((item) => item.id !== att.id);
        renderPendingAttachments();
      });
      card.appendChild(removeBtn);

      els.pendingAttachments.appendChild(card);
    }

    if (state.uploadingCount > 0) {
      const loading = document.createElement("div");
      loading.className = "pending-att-card";
      loading.textContent = `Uploading (${state.uploadingCount})...`;
      els.pendingAttachments.appendChild(loading);
    }
  }

  async function handleSelectedFiles(fileList) {
    const filesArr = Array.from(fileList || []);
    if (!filesArr.length) return;

    const remainingSlots = Math.max(0, 6 - state.pendingAttachments.length);
    const toUpload = filesArr.slice(0, remainingSlots);
    if (!toUpload.length) {
      showStreamError("Maximum 6 attachments per message.");
      return;
    }

    for (const file of toUpload) {
      state.uploadingCount += 1;
      renderPendingAttachments();
      try {
        const resp = await api.uploadFile(file);
        if (resp?.attachment) {
          state.pendingAttachments.push(resp.attachment);
        }
      } catch (err) {
        if (err.status === 401) {
          showLoginScreen();
          break;
        }
        showStreamError(err.message || `Could not upload ${file.name}.`);
      } finally {
        state.uploadingCount = Math.max(0, state.uploadingCount - 1);
        renderPendingAttachments();
      }
    }
  }

  function renderMessages() {
    els.messagesList.innerHTML = "";
    const hasMessages = state.messages.length > 0;
    els.emptyState.classList.toggle("hidden", hasMessages);

    if (!hasMessages) return;

    const lastUserIdx = findLastIndex(state.messages, (m) => m.role === "user");
    const lastAssistantIdx = findLastIndex(state.messages, (m) => m.role === "assistant");

    state.messages.forEach((msg, idx) => {
      const row = document.createElement("div");
      row.className = `message-row ${msg.role}`;

      // Inline edit mode for the last user message
      if (msg.role === "user" && idx === lastUserIdx && state.editingLastUser && !state.isStreaming) {
        const editBox = document.createElement("div");
        editBox.className = "edit-box";

        const textarea = document.createElement("textarea");
        textarea.setAttribute("dir", "auto");
        textarea.value = msg.content;

        const boxActions = document.createElement("div");
        boxActions.className = "edit-box-actions";

        const cancelBtn = document.createElement("button");
        cancelBtn.type = "button";
        cancelBtn.className = "btn btn-secondary btn-sm";
        cancelBtn.textContent = "Cancel";
        cancelBtn.addEventListener("click", () => {
          state.editingLastUser = false;
          renderMessages();
        });

        const saveBtn = document.createElement("button");
        saveBtn.type = "button";
        saveBtn.className = "btn btn-primary btn-sm";
        saveBtn.textContent = "Save & Send";
        saveBtn.addEventListener("click", () => {
          const nextText = textarea.value.trim();
          if (!nextText) return;
          state.editingLastUser = false;
          submitEditLast(nextText);
        });

        boxActions.append(cancelBtn, saveBtn);
        editBox.append(textarea, boxActions);
        row.appendChild(editBox);
        els.messagesList.appendChild(row);
        setTimeout(() => textarea.focus(), 20);
        return;
      }

      if (msg.role === "user" && msg.attachments && msg.attachments.length) {
        const attWrap = document.createElement("div");
        attWrap.className = "msg-attachments";
        for (const att of msg.attachments) {
          if (att.kind === "image" && att.url) {
            const img = document.createElement("img");
            img.className = "msg-att-img";
            img.src = att.url;
            img.alt = att.filename;
            img.addEventListener("click", () => {
              els.imageModalImg.src = att.url;
              showModal(els.imageModal);
            });
            attWrap.appendChild(img);
          } else {
            const chip = document.createElement("span");
            chip.className = "msg-att-file";
            chip.textContent = `📄 ${att.filename}`;
            attWrap.appendChild(chip);
          }
        }
        row.appendChild(attWrap);
      }

      const bubble = document.createElement("div");
      bubble.className = "bubble";
      bubble.setAttribute("dir", "auto");

      if (msg.role === "user") {
        bubble.textContent = msg.content;
        const userWrap = document.createElement("div");
        userWrap.className = "message-user-wrap";
        const avatar = document.createElement("img");
        avatar.className = "msg-avatar";
        avatar.src = "/static/images/profile.jpg";
        avatar.alt = "You";
        userWrap.append(bubble, avatar);
        row.appendChild(userWrap);
      } else {
        bubble.classList.add("markdown-body");
        if (msg.pending && !msg.content) {
          const statusHtml = msg.status
            ? `<div class="tool-status-pill">${msg.status}</div>`
            : "";
          bubble.innerHTML = `${statusHtml}<div class="typing-dots" aria-label="Buddy is typing"><span></span><span></span><span></span></div>`;
        } else {
          md.renderInto(bubble, msg.content);
        }

        if (msg.sources && msg.sources.length) {
          const srcBox = document.createElement("div");
          srcBox.className = "sources-box";
          const srcTitle = document.createElement("div");
          srcTitle.className = "sources-title";
          srcTitle.textContent = "Sources";
          const srcList = document.createElement("div");
          srcList.className = "sources-list";
          for (const src of msg.sources) {
            const a = document.createElement("a");
            a.className = "source-chip";
            a.href = src.url;
            a.target = "_blank";
            a.rel = "noopener noreferrer";
            const label = document.createElement("span");
            label.textContent = src.title || src.url;
            a.appendChild(label);
            srcList.appendChild(a);
          }
          srcBox.append(srcTitle, srcList);
          bubble.appendChild(srcBox);
        }

        row.appendChild(bubble);
      }

      // Message action bar (hidden while actively streaming a pending message)
      if (!msg.pending) {
        const actions = document.createElement("div");
        actions.className = "message-actions";
        actions.appendChild(createCopyActionButton(msg.content));

        if (msg.role === "assistant" && "speechSynthesis" in window) {
          const speakBtn = document.createElement("button");
          speakBtn.type = "button";
          speakBtn.className = "msg-action-btn";
          speakBtn.textContent = "Speak";
          speakBtn.addEventListener("click", () => speakText(msg.content, speakBtn));
          actions.appendChild(speakBtn);
        }

        if (msg.role === "user" && idx === lastUserIdx && !state.isStreaming) {
          const editBtn = document.createElement("button");
          editBtn.type = "button";
          editBtn.className = "msg-action-btn";
          editBtn.textContent = "Edit";
          editBtn.addEventListener("click", () => {
            state.editingLastUser = true;
            renderMessages();
          });
          actions.appendChild(editBtn);
        }

        if (msg.role === "assistant" && idx === lastAssistantIdx && idx === state.messages.length - 1 && !state.isStreaming) {
          const regenBtn = document.createElement("button");
          regenBtn.type = "button";
          regenBtn.className = "msg-action-btn";
          regenBtn.textContent = "Regenerate";
          regenBtn.addEventListener("click", () => triggerRegenerate());
          actions.appendChild(regenBtn);
        }

        row.appendChild(actions);
      }

      els.messagesList.appendChild(row);
    });
  }

  function showStreamError(message, retryFn = null) {
    const existing = els.messagesList.querySelector(".stream-error-card");
    if (existing) existing.remove();

    const card = document.createElement("div");
    card.className = "stream-error-card";
    card.setAttribute("role", "alert");

    const text = document.createElement("span");
    text.textContent = message;
    card.appendChild(text);

    if (retryFn) {
      const retryBtn = document.createElement("button");
      retryBtn.type = "button";
      retryBtn.className = "btn btn-secondary btn-sm";
      retryBtn.textContent = "Retry";
      retryBtn.addEventListener("click", () => {
        card.remove();
        retryFn();
      });
      card.appendChild(retryBtn);
    }

    els.messagesList.appendChild(card);
    scrollToBottom(true);
  }

  // --- Streaming Flows ---
  function setStreamingUI(active) {
    state.isStreaming = active;
    els.sendBtn.classList.toggle("hidden", active);
    els.stopBtn.classList.toggle("hidden", !active);
    els.sendBtn.disabled = active;
  }

  async function runStream(streamStarter, retryFn) {
    if (state.isStreaming) return;
    const existingErr = els.messagesList.querySelector(".stream-error-card");
    if (existingErr) existingErr.remove();

    state.autoScroll = true;
    const controller = new AbortController();
    state.abortController = controller;
    setStreamingUI(true);

    const pendingAssistant = {
      id: `pending-${Date.now()}`,
      role: "assistant",
      content: "",
      status: "",
      sources: [],
      pending: true,
    };
    state.messages.push(pendingAssistant);
    renderMessages();
    scrollToBottom(true);

    let streamBubble = els.messagesList.lastElementChild?.querySelector(".bubble");
    let streamError = null;
    let renderFrameId = null;

    const flushPendingBubble = () => {
      renderFrameId = null;
      if (!streamBubble || !streamBubble.isConnected) {
        renderMessages();
        streamBubble = els.messagesList.lastElementChild?.querySelector(".bubble");
      }
      if (streamBubble) {
        streamBubble.classList.add("markdown-body");
        if (!pendingAssistant.content) {
          const statusHtml = pendingAssistant.status
            ? `<div class="tool-status-pill">${pendingAssistant.status}</div>`
            : "";
          streamBubble.innerHTML = `${statusHtml}<div class="typing-dots" aria-label="Buddy is typing"><span></span><span></span><span></span></div>`;
        } else {
          md.renderInto(streamBubble, pendingAssistant.content);
        }
        scrollToBottom(false);
      }
    };

    const updatePendingBubble = () => {
      if (renderFrameId !== null) return;
      renderFrameId = requestAnimationFrame(flushPendingBubble);
    };

    try {
      await streamStarter(controller.signal, (eventName, payload) => {
        if (eventName === "meta" && payload?.user_message) {
          const lastUserIdx = findLastIndex(state.messages, (m) => m.role === "user");
          if (lastUserIdx !== -1) {
            state.messages[lastUserIdx] = payload.user_message;
          }
        } else if (eventName === "status" && payload?.message) {
          pendingAssistant.status = payload.message;
          updatePendingBubble();
        } else if (eventName === "delta" && payload?.text) {
          pendingAssistant.content += payload.text;
          updatePendingBubble();
        } else if (eventName === "sources" && Array.isArray(payload?.sources)) {
          pendingAssistant.sources = payload.sources;
        } else if (eventName === "memory_saved" && payload?.memory) {
          if (!els.memoriesModal.classList.contains("hidden")) {
            loadMemories();
          }
        } else if (eventName === "title" && payload?.title) {
          els.activeChatTitle.textContent = payload.title;
          els.activeChatTitle.setAttribute("dir", "auto");
        } else if (eventName === "done" && payload?.assistant_message) {
          const idx = state.messages.indexOf(pendingAssistant);
          if (idx !== -1) {
            state.messages[idx] = payload.assistant_message;
          }
        } else if (eventName === "error") {
          streamError = payload?.message || "Reply failed. Please try again.";
        }
      });

      pendingAssistant.pending = false;
      if (streamError && !pendingAssistant.content.trim()) {
        const idx = state.messages.indexOf(pendingAssistant);
        if (idx !== -1) state.messages.splice(idx, 1);
      }
      renderMessages();
      if (streamError) {
        showStreamError(streamError, retryFn);
      } else {
        scrollToBottom(false);
        const lastMsg = state.messages[state.messages.length - 1];
        if (state.autoSpeak && lastMsg && lastMsg.role === "assistant" && lastMsg.content) {
          speakText(lastMsg.content);
        }
      }
      await loadChats();
    } catch (err) {
      if (err.name === "AbortError") {
        pendingAssistant.pending = false;
        if (!pendingAssistant.content.trim()) {
          const idx = state.messages.indexOf(pendingAssistant);
          if (idx !== -1) state.messages.splice(idx, 1);
        }
        renderMessages();
        await loadChats();
      } else if (err.status === 401) {
        showLoginScreen("Your session expired. Please sign in again.");
      } else {
        const idx = state.messages.indexOf(pendingAssistant);
        if (idx !== -1 && !pendingAssistant.content.trim()) {
          state.messages.splice(idx, 1);
        } else {
          pendingAssistant.pending = false;
        }
        renderMessages();
        const friendlyMsg =
          err instanceof TypeError
            ? "Network connection lost. Check your internet and try again."
            : err.message || "Could not complete the request.";
        showStreamError(friendlyMsg, retryFn);
      }
    } finally {
      if (renderFrameId !== null) {
        cancelAnimationFrame(renderFrameId);
        renderFrameId = null;
      }
      state.abortController = null;
      setStreamingUI(false);
    }
  }

  async function sendUserMessage(text, isRetry = false, attachmentsOverride = null) {
    const clean = text.trim();
    const attached = attachmentsOverride ?? state.pendingAttachments;
    if ((!clean && !attached.length) || state.isStreaming || state.uploadingCount > 0) return;

    const displayText = clean || "Please analyze the attached file(s).";
    const attachmentIds = attached.map((a) => a.id);

    if (!state.activeChatId) {
      try {
        const created = await api.createChat("New Chat");
        state.activeChatId = created.chat.id;
        els.activeChatTitle.textContent = created.chat.title;
        await loadChats();
      } catch (err) {
        if (err.status === 401) showLoginScreen();
        else showStreamError(err.message || "Could not create chat.");
        return;
      }
    }

    const usedAttachments = [...attached];
    if (!isRetry) {
      state.messages.push({
        id: `temp-${Date.now()}`,
        role: "user",
        content: displayText,
        attachments: usedAttachments,
      });
      if (!attachmentsOverride) {
        state.pendingAttachments = [];
        renderPendingAttachments();
      }
    }

    const chatId = state.activeChatId;
    await runStream(
      (signal, onEvent) =>
        api.streamMessage(
          chatId,
          {
            content: clean,
            attachment_ids: isRetry ? [] : attachmentIds,
            use_web_search: state.useWebSearch,
            retry_last: isRetry,
          },
          { signal, onEvent }
        ),
      () => sendUserMessage(clean, true, usedAttachments)
    );
  }

  async function triggerRegenerate() {
    if (!state.activeChatId || state.isStreaming) return;
    const last = state.messages[state.messages.length - 1];
    if (last && last.role === "assistant") {
      state.messages.pop();
    }
    const chatId = state.activeChatId;
    await runStream(
      (signal, onEvent) => api.regenerate(chatId, { signal, onEvent }),
      () => triggerRegenerate()
    );
  }

  async function submitEditLast(newContent) {
    if (!state.activeChatId || state.isStreaming) return;
    const lastUserIdx = findLastIndex(state.messages, (m) => m.role === "user");
    if (lastUserIdx === -1) return;
    state.messages[lastUserIdx].content = newContent;
    state.messages.splice(lastUserIdx + 1);

    const chatId = state.activeChatId;
    await runStream(
      (signal, onEvent) => api.editLast(chatId, newContent, state.useWebSearch, { signal, onEvent }),
      () => submitEditLast(newContent)
    );
  }

  // --- Composer Auto-Resize ---
  function autoResizeTextarea() {
    const ta = els.messageInput;
    ta.style.height = "auto";
    ta.style.height = `${Math.min(ta.scrollHeight, 180)}px`;
  }

  // --- Event Bindings ---
  els.togglePassword.addEventListener("click", () => {
    const isHidden = els.loginPassword.type === "password";
    els.loginPassword.type = isHidden ? "text" : "password";
    els.togglePassword.setAttribute("aria-label", isHidden ? "Hide password" : "Show password");
  });

  els.loginForm.addEventListener("submit", async (e) => {
    e.preventDefault();
    els.loginError.classList.add("hidden");
    els.loginSubmit.disabled = true;
    try {
      await api.login(els.loginPassword.value);
      els.loginPassword.value = "";
      await enterApp();
    } catch (err) {
      els.loginError.textContent = err.message || "Sign in failed.";
      els.loginError.classList.remove("hidden");
    } finally {
      els.loginSubmit.disabled = false;
    }
  });

  els.logoutBtn.addEventListener("click", async () => {
    await api.logout().catch(() => {});
    state.activeChatId = null;
    state.messages = [];
    showLoginScreen();
  });

  els.menuBtn.addEventListener("click", openDrawer);
  els.drawerBackdrop.addEventListener("click", closeDrawer);
  els.newChatBtn.addEventListener("click", startNewChat);
  els.mobileNewChatBtn.addEventListener("click", startNewChat);

  els.themeToggleBtn.addEventListener("click", () => {
    const nextIdx = (THEME_MODES.indexOf(state.theme) + 1) % THEME_MODES.length;
    applyTheme(THEME_MODES[nextIdx]);
  });

  let searchTimer = null;
  els.chatSearch.addEventListener("input", () => {
    clearTimeout(searchTimer);
    searchTimer = setTimeout(() => {
      state.searchQuery = els.chatSearch.value.trim();
      loadChats(state.searchQuery);
    }, 220);
  });

  els.messagesViewport.addEventListener("scroll", () => {
    const near = isNearBottom();
    state.autoScroll = near;
    els.jumpLatestBtn.classList.toggle("hidden", near);
  });

  els.jumpLatestBtn.addEventListener("click", () => {
    state.autoScroll = true;
    scrollToBottom(true);
  });

  els.messageInput.addEventListener("input", autoResizeTextarea);
  els.messageInput.addEventListener("keydown", (e) => {
    if (e.key === "Enter" && !e.shiftKey && !isTouchDevice()) {
      e.preventDefault();
      els.composerForm.requestSubmit();
    }
  });

  els.composerForm.addEventListener("submit", (e) => {
    e.preventDefault();
    const val = els.messageInput.value;
    if ((!val.trim() && !state.pendingAttachments.length) || state.isStreaming || state.uploadingCount > 0) return;
    els.messageInput.value = "";
    autoResizeTextarea();
    sendUserMessage(val);
  });

  // Web search toggle
  function syncWebSearchBtn() {
    els.webSearchBtn.classList.toggle("active", state.useWebSearch);
    els.webSearchBtn.setAttribute("aria-pressed", String(state.useWebSearch));
    els.webSearchBtn.title = state.useWebSearch ? "Web search: Auto" : "Web search: Off";
  }

  els.webSearchBtn.addEventListener("click", () => {
    state.useWebSearch = !state.useWebSearch;
    localStorage.setItem("buddy_web_search", String(state.useWebSearch));
    syncWebSearchBtn();
  });

  // File & Image Attach + Drag/Drop + Paste
  els.attachBtn.addEventListener("click", () => els.fileInput.click());
  els.fileInput.addEventListener("change", (e) => {
    handleSelectedFiles(e.target.files);
    els.fileInput.value = "";
  });

  els.composerWrap.addEventListener("dragover", (e) => {
    e.preventDefault();
    els.composerWrap.classList.add("drag-over");
  });
  els.composerWrap.addEventListener("dragleave", () => {
    els.composerWrap.classList.remove("drag-over");
  });
  els.composerWrap.addEventListener("drop", (e) => {
    e.preventDefault();
    els.composerWrap.classList.remove("drag-over");
    if (e.dataTransfer?.files?.length) {
      handleSelectedFiles(e.dataTransfer.files);
    }
  });

  els.messageInput.addEventListener("paste", (e) => {
    const items = Array.from(e.clipboardData?.items || []);
    const pastedFiles = items
      .filter((item) => item.kind === "file")
      .map((item) => item.getAsFile())
      .filter(Boolean);
    if (pastedFiles.length) {
      handleSelectedFiles(pastedFiles);
    }
  });

  // Voice Input (Web Speech API)
  const SpeechRecognition = window.SpeechRecognition || window.webkitSpeechRecognition;
  let recognition = null;
  let isRecording = false;

  if (!SpeechRecognition) {
    els.micBtn.classList.add("hidden");
  } else {
    els.micBtn.addEventListener("click", () => {
      if (isRecording && recognition) {
        recognition.stop();
        return;
      }
      recognition = new SpeechRecognition();
      recognition.lang = state.voiceLang || "en-US";
      recognition.interimResults = false;
      recognition.maxAlternatives = 1;

      recognition.onstart = () => {
        isRecording = true;
        els.micBtn.classList.add("recording");
        els.micBtn.title = "Listening... tap to stop";
      };
      recognition.onresult = (event) => {
        const transcript = Array.from(event.results)
          .map((r) => r[0]?.transcript || "")
          .join(" ")
          .trim();
        if (transcript) {
          const existing = els.messageInput.value.trim();
          els.messageInput.value = existing ? `${existing} ${transcript}` : transcript;
          autoResizeTextarea();
          els.messageInput.focus();
        }
      };
      recognition.onerror = () => {
        isRecording = false;
        els.micBtn.classList.remove("recording");
        els.micBtn.title = "Speak message";
      };
      recognition.onend = () => {
        isRecording = false;
        els.micBtn.classList.remove("recording");
        els.micBtn.title = "Speak message";
      };

      try {
        recognition.start();
      } catch (_) {
        isRecording = false;
        els.micBtn.classList.remove("recording");
      }
    });
  }

  // Export Menu (Markdown / PDF)
  els.exportBtn.addEventListener("click", (e) => {
    e.stopPropagation();
    els.exportMenu.classList.toggle("hidden");
  });

  document.addEventListener("click", () => {
    els.exportMenu.classList.add("hidden");
  });

  els.exportMdBtn.addEventListener("click", () => {
    els.exportMenu.classList.add("hidden");
    if (!state.activeChatId || !state.messages.length) {
      showStreamError("Open a non-empty chat first to export.");
      return;
    }
    window.location.href = api.exportChatUrl(state.activeChatId);
  });

  els.exportPdfBtn.addEventListener("click", () => {
    els.exportMenu.classList.add("hidden");
    if (!state.messages.length) {
      showStreamError("Open a non-empty chat first to print/export as PDF.");
      return;
    }
    closeDrawer();
    window.print();
  });

  // Memories Manager
  async function loadMemories() {
    try {
      const data = await api.listMemories();
      state.memories = data.memories || [];
      renderMemories();
    } catch (err) {
      if (err.status === 401) showLoginScreen();
    }
  }

  function renderMemories() {
    els.memoriesList.innerHTML = "";
    if (!state.memories.length) {
      const empty = document.createElement("div");
      empty.className = "chat-list-empty";
      empty.textContent = "No memories saved yet. Add facts above or ask Buddy to remember something.";
      els.memoriesList.appendChild(empty);
      return;
    }

    for (const mem of state.memories) {
      const card = document.createElement("div");
      card.className = "memory-card";

      if (state.editingMemoryId === mem.id) {
        const input = document.createElement("input");
        input.type = "text";
        input.maxLength = 500;
        input.value = mem.fact;

        const actions = document.createElement("div");
        actions.className = "memory-actions";

        const cancelBtn = document.createElement("button");
        cancelBtn.type = "button";
        cancelBtn.className = "btn btn-secondary btn-sm";
        cancelBtn.textContent = "Cancel";
        cancelBtn.addEventListener("click", () => {
          state.editingMemoryId = null;
          renderMemories();
        });

        const saveBtn = document.createElement("button");
        saveBtn.type = "button";
        saveBtn.className = "btn btn-primary btn-sm";
        saveBtn.textContent = "Save";
        saveBtn.addEventListener("click", async () => {
          const val = input.value.trim();
          if (!val) return;
          await api.updateMemory(mem.id, val, mem.category);
          state.editingMemoryId = null;
          await loadMemories();
        });

        actions.append(cancelBtn, saveBtn);
        card.append(input, actions);
      } else {
        const top = document.createElement("div");
        top.className = "memory-card-top";

        const fact = document.createElement("div");
        fact.className = "memory-fact";
        fact.setAttribute("dir", "auto");
        fact.textContent = mem.fact;

        const badge = document.createElement("span");
        badge.className = "memory-badge";
        badge.textContent = mem.category || "general";

        top.append(fact, badge);

        const actions = document.createElement("div");
        actions.className = "memory-actions";

        const editBtn = document.createElement("button");
        editBtn.type = "button";
        editBtn.className = "msg-action-btn";
        editBtn.textContent = "Edit";
        editBtn.addEventListener("click", () => {
          state.editingMemoryId = mem.id;
          renderMemories();
        });

        const delBtn = document.createElement("button");
        delBtn.type = "button";
        delBtn.className = "msg-action-btn";
        delBtn.textContent = "Delete";
        delBtn.addEventListener("click", async () => {
          await api.deleteMemory(mem.id);
          await loadMemories();
        });

        actions.append(editBtn, delBtn);
        card.append(top, actions);
      }

      els.memoriesList.appendChild(card);
    }
  }

  els.memoriesBtn.addEventListener("click", async () => {
    closeDrawer();
    state.editingMemoryId = null;
    await loadMemories();
    showModal(els.memoriesModal);
  });

  els.memoryAddForm.addEventListener("submit", async (e) => {
    e.preventDefault();
    const fact = els.memoryFactInput.value.trim();
    if (!fact) return;
    try {
      await api.createMemory(fact, els.memoryCategory.value);
      els.memoryFactInput.value = "";
      await loadMemories();
    } catch (err) {
      if (err.status === 401) showLoginScreen();
    }
  });

  els.stopBtn.addEventListener("click", () => {
    if (state.abortController) {
      state.abortController.abort();
    }
  });

  document.querySelectorAll(".chip[data-prompt]").forEach((chip) => {
    chip.addEventListener("click", () => {
      const prompt = chip.getAttribute("data-prompt");
      if (prompt) sendUserMessage(prompt);
    });
  });

  // Settings Modal
  els.settingsBtn.addEventListener("click", async () => {
    closeDrawer();
    await loadSettingsAndModels();
    els.settingModel.innerHTML = "";
    for (const modelName of state.models) {
      const opt = document.createElement("option");
      opt.value = modelName;
      opt.textContent = modelName;
      els.settingModel.appendChild(opt);
    }
    els.settingModel.value = state.settings.model;
    els.settingTemperature.value = String(state.settings.temperature);
    els.temperatureValue.textContent = Number(state.settings.temperature).toFixed(2);
    els.settingSystemPrompt.value = state.settings.system_prompt;
    els.settingAutoSpeak.checked = state.autoSpeak;
    els.settingVoiceLang.value = state.voiceLang;
    els.settingsFeedback.classList.add("hidden");
    showModal(els.settingsModal);
  });

  els.settingTemperature.addEventListener("input", () => {
    els.temperatureValue.textContent = Number(els.settingTemperature.value).toFixed(2);
  });

  els.resetPromptBtn.addEventListener("click", () => {
    els.settingSystemPrompt.value = state.defaultSystemPrompt;
  });

  els.settingsForm.addEventListener("submit", async (e) => {
    e.preventDefault();
    state.autoSpeak = els.settingAutoSpeak.checked;
    state.voiceLang = els.settingVoiceLang.value || "en-US";
    localStorage.setItem("buddy_auto_speak", String(state.autoSpeak));
    localStorage.setItem("buddy_voice_lang", state.voiceLang);
    try {
      const resp = await api.updateSettings({
        model: els.settingModel.value,
        temperature: Number(els.settingTemperature.value),
        system_prompt: els.settingSystemPrompt.value,
      });
      state.settings = resp.settings;
      els.activeModelBadge.textContent = state.settings.model;
      els.settingsFeedback.textContent = "Settings saved.";
      els.settingsFeedback.classList.remove("hidden");
      setTimeout(() => hideModal(els.settingsModal), 600);
    } catch (err) {
      if (err.status === 401) showLoginScreen();
    }
  });

  // Rename Modal
  els.renameForm.addEventListener("submit", async (e) => {
    e.preventDefault();
    const title = els.renameInput.value.trim();
    if (!title || !state.renamingChatId) return;
    try {
      const resp = await api.renameChat(state.renamingChatId, title);
      if (state.activeChatId === state.renamingChatId) {
        els.activeChatTitle.textContent = resp.chat.title;
        els.activeChatTitle.setAttribute("dir", "auto");
      }
      hideModal(els.renameModal);
      await loadChats();
    } catch (err) {
      if (err.status === 401) showLoginScreen();
    }
  });

  document.querySelectorAll("[data-close-modal]").forEach((btn) => {
    btn.addEventListener("click", () => {
      const target = btn.getAttribute("data-close-modal");
      if (target === "settings") hideModal(els.settingsModal);
      if (target === "rename") hideModal(els.renameModal);
      if (target === "memories") hideModal(els.memoriesModal);
      if (target === "image") hideModal(els.imageModal);
    });
  });

  // --- PWA Install, Service Worker & Connectivity ---
  let deferredInstallPrompt = null;

  function syncOnlineStatus() {
    if (els.offlineBanner) {
      els.offlineBanner.classList.toggle("hidden", navigator.onLine);
    }
  }

  window.addEventListener("online", syncOnlineStatus);
  window.addEventListener("offline", syncOnlineStatus);

  window.addEventListener("beforeinstallprompt", (e) => {
    e.preventDefault();
    deferredInstallPrompt = e;
    if (els.installAppBtn) {
      els.installAppBtn.classList.remove("hidden");
    }
  });

  window.addEventListener("appinstalled", () => {
    deferredInstallPrompt = null;
    if (els.installAppBtn) {
      els.installAppBtn.classList.add("hidden");
    }
  });

  if (els.installAppBtn) {
    els.installAppBtn.addEventListener("click", async () => {
      if (!deferredInstallPrompt) return;
      deferredInstallPrompt.prompt();
      await deferredInstallPrompt.userChoice.catch(() => {});
      deferredInstallPrompt = null;
      els.installAppBtn.classList.add("hidden");
    });
  }

  function registerServiceWorker() {
    if ("serviceWorker" in navigator) {
      navigator.serviceWorker.register("/sw.js", { scope: "/" }).catch(() => {});
    }
  }

  // --- Bootstrap ---
  async function init() {
    applyTheme(state.theme);
    syncWebSearchBtn();
    syncOnlineStatus();
    registerServiceWorker();
    try {
      const auth = await api.me();
      if (auth.authenticated) {
        await enterApp();
      } else {
        showLoginScreen();
      }
    } catch (_) {
      showLoginScreen();
    }
  }

  init();
})();
