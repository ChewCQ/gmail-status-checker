(function () {
  "use strict";

  const EMAIL_TOKEN_RE = /^[^\s@]+@[^\s@]+\.[^\s@]+$/;

  function extractEmails(rawText) {
    const seen = new Set();
    const emails = [];
    const lines = String(rawText || "").split(/\r?\n/);

    for (const rawLine of lines) {
      // Discard password/note suffixes after "----" before scanning tokens
      const beforeDash = rawLine.split("----")[0];
      const tokens = beforeDash.split(/[\s,;<>()\[\]"'|]+/);

      for (const rawToken of tokens) {
        if (!rawToken) continue;

        let candidate = rawToken;
        if (candidate.includes(":")) {
          const colonParts = candidate.split(":");
          candidate = colonParts.find((part) => part.includes("@")) || "";
        }

        candidate = candidate.trim().replace(/^[.,]+|[.,]+$/g, "").toLowerCase();
        if (!candidate || !EMAIL_TOKEN_RE.test(candidate)) continue;
        if (seen.has(candidate)) continue;

        seen.add(candidate);
        emails.push(candidate);
      }
    }

    return emails;
  }

  function isPort25BlockedBatch(results, checking) {
    if (checking || !Array.isArray(results) || results.length === 0) {
      return false;
    }
    const gmailResults = results.filter((row) => row && row.status !== "invalid");
    if (gmailResults.length === 0) {
      return false;
    }
    return gmailResults.every(
      (row) =>
        row.status === "unknown" &&
        String(row.detail || "").toLowerCase().includes("port 25")
    );
  }

  if (typeof module !== "undefined" && module.exports) {
    module.exports = { extractEmails, isPort25BlockedBatch };
  }

  if (typeof document === "undefined") {
    return;
  }

  const MAX_BATCH = Number(document.body.dataset.maxBatch) || 20;
  const MAX_PER_IP = Number(document.body.dataset.maxPerIp) || 50;
  const MAX_TOTAL = Number(document.body.dataset.maxTotal) || 1000;
  const TURNSTILE_SITEKEY = (document.body.dataset.turnstileSitekey || "").trim();

  const I18N = {
    en: {
      pageTitle: "Gmail Status Checker",
      appTitle: "Gmail Status Checker",
      appSubtitle: "Check whether old Gmail addresses still accept mail — no login, no API key.",
      inputLabel: "Gmail addresses",
      placeholder:
        "Paste Gmail addresses (new lines, spaces, commas, or semicolons).\nLines like name@gmail.com----password are also accepted — only the email address is extracted in your browser.",
      countZero: "0 addresses found",
      countOne: "1 address found",
      countMany: (n) => `${n} addresses found`,
      limitHint: (max) => `Maximum ${max} per check`,
      checkBtn: "Check",
      checkingBtn: "Checking...",
      clearBtn: "Clear",
      copyActiveBtn: "Copy active",
      copyNotFoundBtn: "Copy not found",
      downloadCsvBtn: "Download CSV",
      copiedFeedback: (n) => `Copied ${n}`,
      progressChecking: (done, total) => `Checking ${done} / ${total}...`,
      progressDone: (done, total) => `Checked ${done} / ${total}`,
      thEmail: "Address",
      thStatus: "Status",
      thManual: "Sign-in confirmation",
      thDetail: "Server reply",
      filterAll: "All",
      confirmedGroupLabel: "Confirmed:",
      emptyFilter: "No results match the current filter.",
      openSignIn: "Open sign-in",
      confirmAria: (email) => `Confirmed status for ${email}`,
      confirmOptions: {
        unconfirmed: "Not confirmed",
        normal: "Normal",
        qr_scan: "QR scan",
        sms_or_banned: "SMS code or banned",
      },
      statuses: {
        active: "Normal, or QR scan only",
        disabled: "SMS code + QR, or banned",
        not_found: "Does not exist",
        full: "Exists, storage full",
        unknown: "Could not check",
        invalid: "Not a Gmail address",
      },
      csvHeaders: ["email", "status", "status_label", "confirmed", "confirmed_label", "detail"],
      noteQr:
        "Normal, or QR scan only: the mailbox accepts mail, but Google may still ask for a QR scan. Open sign-in to confirm.",
      noteInactive:
        "Google may delete accounts unused for 2 years. Sign in to the ones you want to keep.",
      port25Blocked:
        "Your internet connection blocks the check (port 25). This does not mean your accounts have a problem. Try another network.",
      errBusy: "Another check is running. Please wait until it finishes.",
      errMaxBatch: (max) => `Too many addresses. Maximum ${max} per check.`,
      errDailyIpLimit: (limit, remaining) =>
        `Daily limit for your IP reached (${limit} addresses per day, ${remaining} remaining today). Try again tomorrow.`,
      errDailyTotalLimit: (limit, remaining) =>
        `Daily service limit reached (${limit} addresses per day, ${remaining} remaining today). Try again tomorrow.`,
      errTurnstileMissing: "Please complete the Turnstile verification below first.",
      errTurnstileFailed: "Security verification failed or expired. Please complete it again.",
      errNetwork: "Network error while checking addresses.",
      errGeneric: "Check failed.",
    },
    zh: {
      pageTitle: "Gmail 状态检测",
      appTitle: "Gmail 状态检测",
      appSubtitle: "检测旧 Gmail 账号是否仍可正常收信 — 无需登录，无需 API 密钥。",
      inputLabel: "Gmail 邮箱列表",
      placeholder:
        "粘贴 Gmail 邮箱地址（支持换行、空格、逗号或分号分隔）。\n支持 name@gmail.com----密码 格式，浏览器仅提取邮箱地址，其余内容绝不发送到服务端。",
      countZero: "已识别 0 个地址",
      countOne: "已识别 1 个地址",
      countMany: (n) => `已识别 ${n} 个地址`,
      limitHint: (max) => `单次最多 ${max} 个`,
      checkBtn: "开始检测",
      checkingBtn: "检测中...",
      clearBtn: "清空",
      copyActiveBtn: "复制正常地址",
      copyNotFoundBtn: "复制不存在地址",
      downloadCsvBtn: "导出 CSV",
      copiedFeedback: (n) => `已复制 ${n} 个`,
      progressChecking: (done, total) => `正在检测 ${done} / ${total}...`,
      progressDone: (done, total) => `检测完成 ${done} / ${total}`,
      thEmail: "邮箱地址",
      thStatus: "状态",
      thManual: "登录确认",
      thDetail: "服务器返回",
      filterAll: "全部",
      confirmedGroupLabel: "手动确认：",
      emptyFilter: "当前筛选条件下没有结果。",
      openSignIn: "打开登录页",
      confirmAria: (email) => `${email} 的手动确认结果`,
      confirmOptions: {
        unconfirmed: "未确认",
        normal: "正常",
        qr_scan: "需扫码",
        sms_or_banned: "需接码或封禁",
      },
      statuses: {
        active: "正常 / 可能需扫码",
        disabled: "需接码+扫码 / 封禁",
        not_found: "不存在",
        full: "存在，空间已满",
        unknown: "无法判断",
        invalid: "不是 Gmail 地址",
      },
      csvHeaders: ["email", "status", "status_label", "confirmed", "confirmed_label", "detail"],
      noteQr:
        "“正常 / 可能需扫码”表示该邮箱仍可收信，但登录时 Google 仍可能要求扫码。请点击“打开登录页”手动确认。",
      noteInactive:
        "Google 可能会删除连续 2 年未登录使用的账号，请及时登录保留重要账号。",
      port25Blocked:
        "您的网络屏蔽了检测所需的 25 端口，这不代表账号有问题。请换一个网络再试。",
      errBusy: "当前有另一个检测任务正在运行，请稍后再试。",
      errMaxBatch: (max) => `地址数量过多，单次最多检测 ${max} 个。`,
      errDailyIpLimit: (limit, remaining) =>
        `当前 IP 今日检测数量已达上限（每天最多 ${limit} 个地址，今日剩余 ${remaining} 个），请明天再试。`,
      errDailyTotalLimit: (limit, remaining) =>
        `今日全站总检测量已达上限（每天最多 ${limit} 个地址，今日剩余 ${remaining} 个），请明天再试。`,
      errTurnstileMissing: "请先完成下方的人机验证。",
      errTurnstileFailed: "人机验证失败或已过期，请重新验证后再试。",
      errNetwork: "网络请求出错，无法完成检测。",
      errGeneric: "检测失败。",
    },
  };

  const STATUS_ORDER = ["active", "disabled", "not_found", "full", "unknown", "invalid"];
  const CONFIRM_KEYS = ["unconfirmed", "normal", "qr_scan", "sms_or_banned"];

  const state = {
    lang: detectInitialLang(),
    results: [],
    totalTarget: 0,
    checking: false,
    activeFilter: "all",
    abortController: null,
    errorKeyOrText: null,
    turnstileWidgetId: null,
    turnstileToken: "",
  };

  const els = {
    langEn: document.getElementById("lang-en"),
    langZh: document.getElementById("lang-zh"),
    appTitle: document.getElementById("app-title"),
    appSubtitle: document.getElementById("app-subtitle"),
    inputLabel: document.getElementById("input-label"),
    emailInput: document.getElementById("email-input"),
    liveCount: document.getElementById("live-count"),
    limitHint: document.getElementById("limit-hint"),
    clearBtn: document.getElementById("clear-btn"),
    checkBtn: document.getElementById("check-btn"),
    errorBanner: document.getElementById("error-banner"),
    port25Banner: document.getElementById("port25-banner"),
    resultsSection: document.getElementById("results-section"),
    progressText: document.getElementById("progress-text"),
    copyActiveBtn: document.getElementById("copy-active-btn"),
    copyNotFoundBtn: document.getElementById("copy-not-found-btn"),
    downloadCsvBtn: document.getElementById("download-csv-btn"),
    statusFilters: document.getElementById("status-filters"),
    confirmedFilters: document.getElementById("confirmed-filters"),
    thEmail: document.getElementById("th-email"),
    thStatus: document.getElementById("th-status"),
    thManual: document.getElementById("th-manual"),
    thDetail: document.getElementById("th-detail"),
    resultsTbody: document.getElementById("results-tbody"),
    emptyFilterMsg: document.getElementById("empty-filter-msg"),
    noteQr: document.getElementById("note-qr"),
    noteInactive: document.getElementById("note-inactive"),
  };

  function detectInitialLang() {
    try {
      const saved = window.localStorage.getItem("gsc_lang");
      if (saved === "en" || saved === "zh") {
        return saved;
      }
    } catch (_) {
      // Ignore storage restrictions
    }
    const navLang = (navigator.language || "").toLowerCase();
    return navLang.startsWith("zh") ? "zh" : "en";
  }

  function t() {
    return I18N[state.lang];
  }

  function renderStaticText() {
    const dict = t();
    document.documentElement.lang = state.lang === "zh" ? "zh-CN" : "en";
    document.title = dict.pageTitle;

    els.langEn.classList.toggle("active", state.lang === "en");
    els.langZh.classList.toggle("active", state.lang === "zh");

    els.appTitle.textContent = dict.appTitle;
    els.appSubtitle.textContent = dict.appSubtitle;
    els.inputLabel.textContent = dict.inputLabel;
    els.emailInput.placeholder = dict.placeholder;
    els.clearBtn.textContent = dict.clearBtn;
    els.checkBtn.textContent = state.checking ? dict.checkingBtn : dict.checkBtn;

    els.copyActiveBtn.textContent = dict.copyActiveBtn;
    els.copyNotFoundBtn.textContent = dict.copyNotFoundBtn;
    els.downloadCsvBtn.textContent = dict.downloadCsvBtn;

    els.thEmail.textContent = dict.thEmail;
    els.thStatus.textContent = dict.thStatus;
    els.thManual.textContent = dict.thManual;
    els.thDetail.textContent = dict.thDetail;

    els.noteQr.textContent = dict.noteQr;
    els.noteInactive.textContent = dict.noteInactive;
    els.emptyFilterMsg.textContent = dict.emptyFilter;
  }

  function updateInputCount() {
    const dict = t();
    const extracted = extractEmails(els.emailInput.value);
    const n = extracted.length;

    if (n === 0) {
      els.liveCount.textContent = dict.countZero;
    } else if (n === 1) {
      els.liveCount.textContent = dict.countOne;
    } else {
      els.liveCount.textContent = dict.countMany(n);
    }

    if (n > MAX_BATCH) {
      els.limitHint.textContent = dict.limitHint(MAX_BATCH);
      els.limitHint.hidden = false;
    } else {
      els.limitHint.textContent = "";
      els.limitHint.hidden = true;
    }

    els.checkBtn.disabled = state.checking || n === 0;
  }

  function setError(errorSpec) {
    state.errorKeyOrText = errorSpec;
    renderError();
  }

  function renderError() {
    if (!state.errorKeyOrText) {
      els.errorBanner.hidden = true;
      els.errorBanner.textContent = "";
      return;
    }
    const dict = t();
    let msg;
    if (typeof state.errorKeyOrText === "string") {
      msg = state.errorKeyOrText;
    } else if (state.errorKeyOrText.key === "busy") {
      msg = dict.errBusy;
    } else if (state.errorKeyOrText.key === "max_batch") {
      msg = dict.errMaxBatch(MAX_BATCH);
    } else if (state.errorKeyOrText.key === "daily_ip_limit") {
      msg = dict.errDailyIpLimit(
        state.errorKeyOrText.limit ?? MAX_PER_IP,
        state.errorKeyOrText.remaining ?? 0
      );
    } else if (state.errorKeyOrText.key === "daily_total_limit") {
      msg = dict.errDailyTotalLimit(
        state.errorKeyOrText.limit ?? MAX_TOTAL,
        state.errorKeyOrText.remaining ?? 0
      );
    } else if (state.errorKeyOrText.key === "turnstile_missing") {
      msg = dict.errTurnstileMissing;
    } else if (state.errorKeyOrText.key === "turnstile_failed") {
      msg = dict.errTurnstileFailed;
    } else if (state.errorKeyOrText.key === "network") {
      msg = dict.errNetwork;
    } else {
      msg = dict.errGeneric;
    }
    els.errorBanner.textContent = msg;
    els.errorBanner.hidden = false;
  }

  function renderPort25Banner() {
    if (isPort25BlockedBatch(state.results, state.checking)) {
      els.port25Banner.textContent = t().port25Blocked;
      els.port25Banner.hidden = false;
    } else {
      els.port25Banner.textContent = "";
      els.port25Banner.hidden = true;
    }
  }

  function buildCounts() {
    const statusCounts = {
      all: state.results.length,
      active: 0,
      disabled: 0,
      not_found: 0,
      full: 0,
      unknown: 0,
      invalid: 0,
    };
    const confirmCounts = {
      unconfirmed: 0,
      normal: 0,
      qr_scan: 0,
      sms_or_banned: 0,
    };

    for (const row of state.results) {
      if (Object.prototype.hasOwnProperty.call(statusCounts, row.status)) {
        statusCounts[row.status] += 1;
      }
      if (row.status === "active") {
        const key = row.confirmed || "unconfirmed";
        if (Object.prototype.hasOwnProperty.call(confirmCounts, key)) {
          confirmCounts[key] += 1;
        }
      }
    }
    return { statusCounts, confirmCounts };
  }

  function createFilterChip(filterValue, label, count) {
    const btn = document.createElement("button");
    btn.type = "button";
    btn.className = "filter-chip";
    if (state.activeFilter === filterValue) {
      btn.classList.add("active");
    }

    const labelSpan = document.createElement("span");
    labelSpan.textContent = label;
    const countSpan = document.createElement("span");
    countSpan.className = "filter-chip-count";
    countSpan.textContent = `(${count})`;

    btn.appendChild(labelSpan);
    btn.appendChild(countSpan);

    btn.addEventListener("click", () => {
      state.activeFilter = filterValue;
      renderResults();
    });
    return btn;
  }

  function matchesFilter(row) {
    if (state.activeFilter === "all") return true;
    if (state.activeFilter.startsWith("confirmed:")) {
      const target = state.activeFilter.slice("confirmed:".length);
      return row.status === "active" && (row.confirmed || "unconfirmed") === target;
    }
    return row.status === state.activeFilter;
  }

  function buildSignInUrl(email) {
    return (
      "https://accounts.google.com/AccountChooser?Email=" +
      encodeURIComponent(email) +
      "&continue=https%3A%2F%2Fmail.google.com%2F"
    );
  }

  function renderFilterBars() {
    const dict = t();
    const { statusCounts, confirmCounts } = buildCounts();

    els.copyActiveBtn.disabled = statusCounts.active === 0;
    els.copyNotFoundBtn.disabled = statusCounts.not_found === 0;
    els.downloadCsvBtn.disabled = state.results.length === 0;

    els.statusFilters.replaceChildren();
    els.statusFilters.appendChild(createFilterChip("all", dict.filterAll, statusCounts.all));
    for (const statusKey of STATUS_ORDER) {
      els.statusFilters.appendChild(
        createFilterChip(statusKey, dict.statuses[statusKey], statusCounts[statusKey])
      );
    }

    els.confirmedFilters.replaceChildren();
    if (statusCounts.active > 0) {
      els.confirmedFilters.hidden = false;
      const groupLabel = document.createElement("span");
      groupLabel.className = "filter-group-label";
      groupLabel.textContent = dict.confirmedGroupLabel;
      els.confirmedFilters.appendChild(groupLabel);

      for (const confirmKey of CONFIRM_KEYS) {
        els.confirmedFilters.appendChild(
          createFilterChip(
            `confirmed:${confirmKey}`,
            dict.confirmOptions[confirmKey],
            confirmCounts[confirmKey]
          )
        );
      }
    } else {
      els.confirmedFilters.hidden = true;
    }
  }

  function renderResults() {
    renderPort25Banner();
    const hasSection = state.checking || state.results.length > 0;
    els.resultsSection.hidden = !hasSection;
    if (!hasSection) return;

    const dict = t();
    const done = state.results.length;
    const total = state.totalTarget || done;
    els.progressText.textContent = state.checking
      ? dict.progressChecking(done, total)
      : dict.progressDone(done, total);

    renderFilterBars();

    const filteredRows = state.results.filter(matchesFilter);
    const fragment = document.createDocumentFragment();

    for (const row of filteredRows) {
      const tr = document.createElement("tr");

      const tdEmail = document.createElement("td");
      tdEmail.className = "cell-email";
      tdEmail.textContent = row.email;
      tr.appendChild(tdEmail);

      const tdStatus = document.createElement("td");
      const badge = document.createElement("span");
      badge.className = `status-badge status-${row.status}`;
      badge.textContent = dict.statuses[row.status] || row.status;
      tdStatus.appendChild(badge);
      tr.appendChild(tdStatus);

      const tdManual = document.createElement("td");
      if (row.status === "active") {
        const controls = document.createElement("div");
        controls.className = "manual-controls";

        const link = document.createElement("a");
        link.className = "signin-link";
        link.href = buildSignInUrl(row.email);
        link.target = "_blank";
        link.rel = "noopener noreferrer";
        link.textContent = dict.openSignIn;
        controls.appendChild(link);

        const select = document.createElement("select");
        select.className = "confirm-select";
        select.setAttribute("aria-label", dict.confirmAria(row.email));
        for (const confirmKey of CONFIRM_KEYS) {
          const opt = document.createElement("option");
          opt.value = confirmKey;
          opt.textContent = dict.confirmOptions[confirmKey];
          select.appendChild(opt);
        }
        select.value = row.confirmed || "unconfirmed";
        select.addEventListener("change", () => {
          row.confirmed = select.value;
          if (state.activeFilter.startsWith("confirmed:")) {
            renderResults();
          } else {
            renderFilterBars();
          }
        });
        controls.appendChild(select);

        tdManual.appendChild(controls);
      }
      tr.appendChild(tdManual);

      const tdDetail = document.createElement("td");
      tdDetail.className = "cell-detail";
      tdDetail.textContent = row.detail || "";
      tr.appendChild(tdDetail);

      fragment.appendChild(tr);
    }

    els.resultsTbody.replaceChildren(fragment);
    els.emptyFilterMsg.hidden = filteredRows.length > 0 || state.results.length === 0;
  }

  function getTurnstileToken() {
    if (state.turnstileToken) return state.turnstileToken;
    if (window.turnstile && state.turnstileWidgetId !== null) {
      try {
        return window.turnstile.getResponse(state.turnstileWidgetId) || "";
      } catch (_) {
        return "";
      }
    }
    return "";
  }

  function resetTurnstileWidget() {
    if (!TURNSTILE_SITEKEY || !window.turnstile || state.turnstileWidgetId === null) {
      return;
    }
    try {
      window.turnstile.reset(state.turnstileWidgetId);
    } catch (_) {
      // Ignore reset failures
    }
    state.turnstileToken = "";
  }

  window.onTurnstileLoad = function () {
    const container = document.getElementById("turnstile-container");
    if (!TURNSTILE_SITEKEY || !container || !window.turnstile) return;

    state.turnstileWidgetId = window.turnstile.render("#turnstile-container", {
      sitekey: TURNSTILE_SITEKEY,
      action: "check",
      theme: "auto",
      callback: function (token) {
        state.turnstileToken = token || "";
        if (
          state.errorKeyOrText &&
          (state.errorKeyOrText.key === "turnstile_missing" ||
            state.errorKeyOrText.key === "turnstile_failed")
        ) {
          setError(null);
        }
      },
      "expired-callback": function () {
        state.turnstileToken = "";
      },
      "error-callback": function () {
        state.turnstileToken = "";
      },
    });
  };

  async function startCheck() {
    if (state.checking) return;

    const emails = extractEmails(els.emailInput.value);
    if (emails.length === 0) return;

    let turnstileToken = "";
    if (TURNSTILE_SITEKEY) {
      turnstileToken = getTurnstileToken();
      if (!turnstileToken) {
        setError({ key: "turnstile_missing" });
        return;
      }
    }

    setError(null);
    state.results = [];
    state.totalTarget = emails.length;
    state.activeFilter = "all";
    state.checking = true;
    state.abortController = new AbortController();

    renderStaticText();
    updateInputCount();
    renderResults();

    try {
      const requestBody = { emails };
      if (TURNSTILE_SITEKEY) {
        requestBody["cf-turnstile-response"] = turnstileToken;
      }

      const response = await fetch("/api/check", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(requestBody),
        signal: state.abortController.signal,
      });

      if (!response.ok) {
        let payload = null;
        try {
          payload = await response.json();
        } catch (_) {
          // Ignore invalid JSON error body
        }

        const errCode = payload && payload.code ? String(payload.code) : "";
        const serverError = payload && payload.error ? String(payload.error) : "";

        if (errCode === "daily_ip_limit") {
          setError({
            key: "daily_ip_limit",
            limit: payload.limit,
            remaining: payload.remaining,
          });
        } else if (errCode === "daily_total_limit") {
          setError({
            key: "daily_total_limit",
            limit: payload.limit,
            remaining: payload.remaining,
          });
        } else if (errCode === "turnstile_failed" || response.status === 403) {
          setError({ key: "turnstile_failed" });
        } else if (errCode === "busy" || response.status === 429) {
          setError({ key: "busy" });
        } else if (errCode === "max_batch" || (response.status === 400 && emails.length > MAX_BATCH)) {
          setError({ key: "max_batch" });
        } else if (serverError) {
          setError(serverError);
        } else {
          setError({ key: "generic" });
        }
        return;
      }

      if (!response.body) {
        setError({ key: "network" });
        return;
      }

      const reader = response.body.getReader();
      const decoder = new TextDecoder();
      let buffer = "";

      while (true) {
        const { value, done } = await reader.read();
        if (done) break;
        buffer += decoder.decode(value, { stream: true });

        let newlineIndex;
        while ((newlineIndex = buffer.indexOf("\n")) !== -1) {
          const line = buffer.slice(0, newlineIndex).trim();
          buffer = buffer.slice(newlineIndex + 1);
          if (line) {
            appendResultLine(line);
          }
        }
      }

      buffer += decoder.decode();
      if (buffer.trim()) {
        appendResultLine(buffer.trim());
      }
    } catch (err) {
      if (err && err.name === "AbortError") {
        return;
      }
      setError({ key: "network" });
    } finally {
      state.checking = false;
      state.abortController = null;
      resetTurnstileWidget();
      renderStaticText();
      updateInputCount();
      renderResults();
    }
  }

  function appendResultLine(line) {
    try {
      const item = JSON.parse(line);
      state.results.push({
        email: String(item.email || ""),
        status: String(item.status || "unknown"),
        detail: String(item.detail || ""),
        confirmed: "unconfirmed",
      });
      renderResults();
    } catch (_) {
      // Ignore malformed trailing line
    }
  }

  function clearAll() {
    if (state.abortController) {
      state.abortController.abort();
      state.abortController = null;
    }
    state.checking = false;
    state.results = [];
    state.totalTarget = 0;
    state.activeFilter = "all";
    els.emailInput.value = "";
    setError(null);
    renderStaticText();
    updateInputCount();
    renderResults();
  }

  async function copyAddressesByStatus(targetStatus, buttonEl) {
    const matches = state.results
      .filter((row) => row.status === targetStatus)
      .map((row) => row.email);
    if (matches.length === 0) return;

    const text = matches.join("\n");
    let copied = false;
    try {
      if (navigator.clipboard && navigator.clipboard.writeText) {
        await navigator.clipboard.writeText(text);
        copied = true;
      }
    } catch (_) {
      copied = false;
    }

    if (!copied) {
      const helper = document.createElement("textarea");
      helper.value = text;
      helper.setAttribute("readonly", "");
      helper.style.position = "fixed";
      helper.style.opacity = "0";
      document.body.appendChild(helper);
      helper.select();
      try {
        copied = document.execCommand("copy");
      } catch (_) {
        copied = false;
      }
      document.body.removeChild(helper);
    }

    if (copied) {
      buttonEl.textContent = t().copiedFeedback(matches.length);
      window.setTimeout(() => {
        renderStaticText();
      }, 1500);
    }
  }

  function escapeCsvCell(value, neutralizeFormula) {
    let str = String(value == null ? "" : value);
    if (neutralizeFormula && /^[=+\-@]/.test(str)) {
      str = `'${str}`;
    }
    return `"${str.replace(/"/g, '""')}"`;
  }

  function downloadCsv() {
    if (state.results.length === 0) return;
    const dict = t();
    const lines = [dict.csvHeaders.map((h) => escapeCsvCell(h, false)).join(",")];

    for (const row of state.results) {
      const statusLabel = dict.statuses[row.status] || row.status;
      const confirmedKey = row.status === "active" ? row.confirmed || "unconfirmed" : "";
      const confirmedLabel =
        row.status === "active" ? dict.confirmOptions[confirmedKey] || "" : "";

      lines.push(
        [
          escapeCsvCell(row.email, false),
          escapeCsvCell(row.status, false),
          escapeCsvCell(statusLabel, false),
          escapeCsvCell(confirmedKey, false),
          escapeCsvCell(confirmedLabel, false),
          escapeCsvCell(row.detail, true),
        ].join(",")
      );
    }

    const csvContent = "\uFEFF" + lines.join("\r\n");
    const blob = new Blob([csvContent], { type: "text/csv;charset=utf-8;" });
    const url = URL.createObjectURL(blob);
    const link = document.createElement("a");
    link.href = url;
    link.download = "gmail-status-results.csv";
    document.body.appendChild(link);
    link.click();
    document.body.removeChild(link);
    URL.revokeObjectURL(url);
  }

  function setLang(lang) {
    if (lang !== "en" && lang !== "zh") return;
    state.lang = lang;
    try {
      window.localStorage.setItem("gsc_lang", lang);
    } catch (_) {
      // Ignore storage restrictions
    }
    renderStaticText();
    updateInputCount();
    renderError();
    renderResults();
  }

  els.langEn.addEventListener("click", () => setLang("en"));
  els.langZh.addEventListener("click", () => setLang("zh"));
  els.emailInput.addEventListener("input", updateInputCount);
  els.checkBtn.addEventListener("click", startCheck);
  els.clearBtn.addEventListener("click", clearAll);
  els.copyActiveBtn.addEventListener("click", () =>
    copyAddressesByStatus("active", els.copyActiveBtn)
  );
  els.copyNotFoundBtn.addEventListener("click", () =>
    copyAddressesByStatus("not_found", els.copyNotFoundBtn)
  );
  els.downloadCsvBtn.addEventListener("click", downloadCsv);

  renderStaticText();
  updateInputCount();
})();
