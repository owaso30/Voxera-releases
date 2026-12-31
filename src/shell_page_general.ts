import { invoke } from "./platform_api";
import {
  formatHotkeyDisplay,
  hotkeysConflict,
  isModifierOnlyBinding,
  parseHotkeyFromKeyboardEvent,
  soloBindingFromModifierCode,
} from "./hotkey_capture";
import { S } from "./strings";
import { shell } from "./shell_state";
import { requestRender } from "./shell_runtime";
import {
  applyUsageDisplay,
  detachHotkeyCaptureListener,
  el,
  engineCmd,
  fillLanguageSelect,
  isUiLanguageCode,
  mergeSettingsPatch,
  oauthSignInButton,
  readData,
  saveSettings,
} from "./shell_helpers";
import type { UsageStatsPayload } from "./shell_types";

let hotkeyPageCleanup: (() => void) | null = null;

export function renderSettingsGeneral(container: HTMLElement) {
  if (hotkeyPageCleanup) {
    hotkeyPageCleanup();
    hotkeyPageCleanup = null;
  }
  detachHotkeyCaptureListener();
  container.innerHTML = "";
  const wrap = el("div", "panel spc-panel panel--settings-subpage history-panel");
  wrap.append(
    el("h1", "panel-title", S.navGeneral),
    el("p", "settings-panel-lead", S.settingsGeneralPanelLead),
  );

  const accSigned = el("div", "acc-signed");
  const accIdRow = el("div", "acc-identity");
  const accIdAvatar = el("div", "spc-card__icon");
  accIdAvatar.innerHTML =
    '<svg class="spc-card__icon-svg" xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M20 21v-2a4 4 0 0 0-4-4H8a4 4 0 0 0-4 4v2" /><circle cx="12" cy="7" r="4" /></svg>';
  const accIdMain = el("div", "acc-identity-main");
  const accEmailRow = el("div", "acc-email-row");
  const accProBadge = el("span", "acc-pro-badge", S.accountProBadge);
  const accFreeBadge = el("span", "acc-free-badge", S.accountFreeBadge);
  const accEmail = el("div", "acc-email", "");
  accEmailRow.append(accProBadge, accFreeBadge, accEmail);
  accIdMain.append(accEmailRow);
  accIdRow.append(accIdAvatar, accIdMain);
  const accUsageBucket = el("div", "acc-usage-bucket");
  accSigned.append(accIdRow, accUsageBucket);
  accSigned.style.display = "none";
  const accLines = el("div", "account-status-stack acc-account-stack");
  accLines.append(accSigned);
  const accRow = el("div", "btn-row acc-account-actions");

  function refreshUsageStats() {
    if (shell.usageStatsCache) {
      applyUsageDisplay(accUsageBucket, shell.usageStatsCache);
    } else {
      applyUsageDisplay(accUsageBucket, null);
    }
    void (async () => {
      try {
        const raw = await readData("account");
        const accJson = raw as { session_token?: string } | null;
        if (!accJson?.session_token) {
          shell.usageStatsCache = null;
          applyUsageDisplay(accUsageBucket, null);
          return;
        }
        const s = (await engineCmd("usage_stats", 12_000)) as UsageStatsPayload;
        shell.usageStatsCache = s;
        applyUsageDisplay(accUsageBucket, s);
      } catch {
        if (!shell.usageStatsCache) applyUsageDisplay(accUsageBucket, null);
      }
    })();
  }
  const btnInGoogle = oauthSignInButton("google", S.accountSignInGoogle);
  const btnInMicrosoft = oauthSignInButton(
    "microsoft",
    S.accountSignInMicrosoft,
  );
  const oauthBlock = el("div", "oauth-signin-block");
  const oauthBtnRow = el("div", "oauth-signin-buttons");
  oauthBtnRow.append(btnInGoogle, btnInMicrosoft);
  oauthBlock.append(
    el("span", "oauth-signin-prefix", S.accountSignInWithPrefix),
    oauthBtnRow,
  );
  const btnUp = el("button", "btn primary", S.accountUpgrade);
  const btnMan = el("button", "btn primary", S.accountManage);
  const btnOut = el("button", "btn secondary", S.accountSignOut);

  function applyAccountUi(
    raw: {
      session_token?: string;
      user?: Record<string, unknown>;
    } | null | undefined,
    options?: { refreshUsage?: boolean },
  ) {
    if (!raw || raw === null) {
      accSigned.style.display = "none";
      accLines.style.display = "none";
      accEmail.textContent = "";
      accProBadge.classList.remove("acc-pro-badge--active");
      accFreeBadge.classList.remove("acc-free-badge--active");
      applyUsageDisplay(accUsageBucket, null);
      oauthBlock.style.display = "";
      btnUp.style.display = "none";
      btnMan.style.display = "none";
      btnOut.style.display = "none";
      accRow.classList.add("acc-account-actions--signed-out");
      accRow.classList.remove("acc-account-actions--signed-in");
      return;
    }
    const tok = raw.session_token;
    const u = raw.user;
    const email = (u?.email as string) || "";
    const plan = (u?.plan_type as string) || "free";
    const pro = plan.toLowerCase() === "pro";
    if (tok && u) {
      accEmail.textContent = email;
      if (pro) {
        accProBadge.classList.add("acc-pro-badge--active");
        accFreeBadge.classList.remove("acc-free-badge--active");
      } else {
        accProBadge.classList.remove("acc-pro-badge--active");
        accFreeBadge.classList.add("acc-free-badge--active");
      }
      accLines.style.display = "";
      accSigned.style.display = "";
      oauthBlock.style.display = "none";
      btnUp.style.display = pro ? "none" : "inline-block";
      btnMan.style.display = pro ? "inline-block" : "none";
      btnOut.style.display = "inline-block";
      accRow.classList.remove("acc-account-actions--signed-out");
      accRow.classList.add("acc-account-actions--signed-in");
      if (options?.refreshUsage !== false) refreshUsageStats();
    } else {
      shell.usageStatsCache = null;
      accSigned.style.display = "none";
      accLines.style.display = "none";
      accEmail.textContent = "";
      accProBadge.classList.remove("acc-pro-badge--active");
      accFreeBadge.classList.remove("acc-free-badge--active");
      applyUsageDisplay(accUsageBucket, null);
      oauthBlock.style.display = "";
      btnUp.style.display = "none";
      btnMan.style.display = "none";
      btnOut.style.display = "none";
      accRow.classList.add("acc-account-actions--signed-out");
      accRow.classList.remove("acc-account-actions--signed-in");
    }
  }

  async function refreshAccountUi() {
    const raw = await readData("account");
    applyAccountUi(
      raw as {
        session_token?: string;
        user?: Record<string, unknown>;
      } | null,
    );
  }

  async function runOAuthLogin(provider: "google" | "microsoft") {
    btnInGoogle.disabled = true;
    btnInMicrosoft.disabled = true;
    try {
      await engineCmd("oauth_login", 130_000, { provider });
      await requestRender();
    } catch {
      /* キャンセル/拒否/例外: エンジンは error 応答。UI を再描画して inert/ナビを正す */
      await requestRender();
    } finally {
      btnInGoogle.disabled = false;
      btnInMicrosoft.disabled = false;
    }
  }

  btnInGoogle.addEventListener("click", async () => {
    await runOAuthLogin("google");
  });
  btnInMicrosoft.addEventListener("click", async () => {
    await runOAuthLogin("microsoft");
  });
  btnOut.addEventListener("click", async () => {
    await invoke("account_logout");
    await requestRender();
  });
  btnUp.addEventListener("click", async () => {
    btnUp.disabled = true;
    try {
      const r = (await engineCmd("polar_checkout", 45_000)) as {
        url?: string;
      };
      if (!r?.url) {
        throw new Error("Checkout URL was empty.");
      }
      shell.checkoutReturnPending = true;
      shell.checkoutBlurredSinceOpen = false;
      await invoke("open_external_url", { url: r.url });
    } catch (e) {
      const msg = e instanceof Error ? e.message : String(e);
      alert(msg.trim() || "Could not open checkout.");
    } finally {
      btnUp.disabled = false;
    }
  });
  btnMan.addEventListener("click", async () => {
    try {
      const r = (await engineCmd("polar_portal", 30_000)) as { url?: string };
      if (r?.url) await invoke("open_external_url", { url: r.url });
      else alert("Could not open customer portal.");
    } catch {
      alert("Could not open customer portal.");
    }
  });

  accRow.append(oauthBlock, btnUp, btnMan, btnOut);
  applyAccountUi(shell.accountCache, { refreshUsage: shell.accountSignedIn });
  void refreshAccountUi();

  const accBody = el("div", "spc-card-body spc-card-body--account");
  accBody.append(accLines, accRow);
  const accCard = el("div", "settings-card spc-hero settings-card-elevated");
  accCard.append(accBody);

  if (!shell.accountSignedIn) {
    const onlyStack = el("div", "settings-stack");
    onlyStack.append(accCard);
    wrap.append(onlyStack);
    container.append(wrap);
    return;
  }

  const gated = el("div", "settings-gated");

  // Language
  const langSel = el("select", "input input-block") as HTMLSelectElement;
  fillLanguageSelect(langSel);
  {
    const raw = (shell.settingsCache.language as string) || "ja";
    langSel.value = isUiLanguageCode(raw) ? raw : "ja";
  }
  langSel.addEventListener("change", async () => {
    mergeSettingsPatch({ language: langSel.value });
    await saveSettings();
  });
  const langField = el("div", "field");
  langField.append(langSel);

  const appHead = el("div", "spc-card__head");
  const appIcon = el("div", "spc-card__icon");
  appIcon.innerHTML =
    '<svg class="spc-card__icon-svg" xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><rect x="2" y="3" width="20" height="14" rx="2" /><path d="M8 21h8M12 17v4" /></svg>';
  const appTitle = el("div", "spc-card__head-text");
  appTitle.append(el("div", "settings-card-title", S.settingsGeneralCardApp));
  appHead.append(appIcon, appTitle);
  const appBody = el("div", "spc-card-body");
  appBody.append(langField);
  const appCard = el("div", "settings-card spc-hero settings-card-elevated");
  appCard.append(appHead, appBody);

  // Hotkey (press keys to register)
  const hkMain = el("div", "gen-hotkey-inner");
  function fillPills(target: HTMLElement, display: string, emptyLabel: string) {
    target.replaceChildren();
    const parts = display
      .split(/\s*\+\s*/)
      .map((p) => p.trim())
      .filter(Boolean);
    if (parts.length === 0) {
      target.append(el("span", "gen-kbd", emptyLabel));
      return;
    }
    for (let i = 0; i < parts.length; i++) {
      if (i > 0) target.append(el("span", "gen-kbd-join", "+"));
      target.append(el("span", "gen-kbd", parts[i]!));
    }
  }
  function buildHotkeySection(
    title: string,
    pills: HTMLElement,
    buttons: HTMLElement[],
  ): HTMLElement {
    const section = el("div", "gen-hotkey-section");
    section.append(el("div", "gen-hotkey-section-title", title));
    const box = el("div", "gen-hotkey-block");
    const statusRow = el("div", "gen-hotkey-status");
    statusRow.append(
      el("span", "gen-hotkey-status-label", S.settingsHotkeyCurrent),
      pills,
    );
    box.append(statusRow);
    const capRow = el("div", "gen-hotkey-cap-row");
    capRow.append(...buttons);
    section.append(box, capRow);
    return section;
  }
  const curPills = el("span", "gen-hotkey-pills");
  function refreshHotkeyDisplay() {
    const display = formatHotkeyDisplay(
      (shell.settingsCache.hotkey_modifier as string) || "",
      (shell.settingsCache.hotkey_key as string) || "left shift",
    );
    fillPills(curPills, display, "—");
  }
  refreshHotkeyDisplay();
  const captureBtn = el("button", "btn secondary gen-hotkey-set-btn", S.settingsHotkeyCapture);
  const listenNote = el("p", "gen-hotkey-listen hint small");
  listenNote.style.display = "none";
  const errorNote = el("p", "gen-hotkey-error hint small");
  errorNote.style.display = "none";
  hkMain.append(buildHotkeySection(S.settingsHotkeyRecord, curPills, [captureBtn]));

  const pastePills = el("span", "gen-hotkey-pills");
  function refreshPasteDisplay() {
    const key = ((shell.settingsCache.hotkey_paste_key as string) || "").trim();
    if (!key) {
      fillPills(pastePills, "", S.settingsHotkeyUnset);
      return;
    }
    fillPills(
      pastePills,
      formatHotkeyDisplay(
        (shell.settingsCache.hotkey_paste_modifier as string) || "",
        key,
      ),
      S.settingsHotkeyUnset,
    );
  }
  refreshPasteDisplay();
  const pasteCaptureBtn = el(
    "button",
    "btn secondary gen-hotkey-set-btn",
    S.settingsHotkeyCapture,
  );
  const pasteClearBtn = el(
    "button",
    "btn secondary gen-hotkey-set-btn",
    S.settingsHotkeyClear,
  );
  hkMain.append(
    buildHotkeySection(S.settingsHotkeyPaste, pastePills, [
      pasteCaptureBtn,
      pasteClearBtn,
    ]),
  );
  hkMain.append(listenNote);
  hkMain.append(errorNote);

  let capturingHotkey = false;
  let captureTarget: "record" | "paste" = "record";
  /** 修飾キーを押しっぱなしにして2つ目を待っているとき、その1つ目の KeyboardEvent.code */
  let chordPendingFirstCode: string | null = null;
  function showHotkeyError(message: string) {
    errorNote.textContent = message;
    errorNote.style.display = message ? "block" : "none";
  }
  function setEngineCapture(active: boolean) {
    void engineCmd("set_hotkey_capture", 5_000, { active }).catch(() => {
      /* 収集表示は UI 側で続ける */
    });
  }
  function stopHotkeyCapture() {
    capturingHotkey = false;
    chordPendingFirstCode = null;
    detachHotkeyCaptureListener();
    captureBtn.textContent = S.settingsHotkeyCapture;
    pasteCaptureBtn.textContent = S.settingsHotkeyCapture;
    listenNote.style.display = "none";
    listenNote.textContent = "";
    setEngineCapture(false);
  }
  function applyParsedHotkey(parsed: {
    modifier: string;
    key: string;
  }) {
    const nextRecordMod =
      captureTarget === "record"
        ? parsed.modifier
        : ((shell.settingsCache.hotkey_modifier as string) || "");
    const nextRecordKey =
      captureTarget === "record"
        ? parsed.key
        : ((shell.settingsCache.hotkey_key as string) || "left shift");
    const nextPasteMod =
      captureTarget === "paste"
        ? parsed.modifier
        : ((shell.settingsCache.hotkey_paste_modifier as string) || "");
    const nextPasteKey =
      captureTarget === "paste"
        ? parsed.key
        : ((shell.settingsCache.hotkey_paste_key as string) || "");
    if (
      hotkeysConflict(nextRecordMod, nextRecordKey, nextPasteMod, nextPasteKey)
    ) {
      showHotkeyError(S.settingsHotkeyConflict);
      stopHotkeyCapture();
      return;
    }
    if (captureTarget === "record") {
      mergeSettingsPatch({
        hotkey_modifier: parsed.modifier,
        hotkey_key: parsed.key,
      });
    } else {
      mergeSettingsPatch({
        hotkey_paste_modifier: parsed.modifier,
        hotkey_paste_key: parsed.key,
      });
    }
    void (async () => {
      try {
        await saveSettings();
        showHotkeyError("");
        refreshHotkeyDisplay();
        refreshPasteDisplay();
      } catch {
        showHotkeyError(S.settingsHotkeySaveFailed);
      }
      stopHotkeyCapture();
    })();
  }
  function startHotkeyCapture(target: "record" | "paste") {
    if (capturingHotkey && captureTarget === target) {
      stopHotkeyCapture();
      return;
    }
    stopHotkeyCapture();
    capturingHotkey = true;
    captureTarget = target;
    chordPendingFirstCode = null;
    showHotkeyError("");
    const activeBtn = target === "record" ? captureBtn : pasteCaptureBtn;
    activeBtn.textContent = S.settingsHotkeyCancel;
    listenNote.textContent = S.settingsHotkeyListening;
    listenNote.style.display = "block";
    setEngineCapture(true);
    shell.hotkeyKeyupListener = (e: KeyboardEvent) => {
      if (!capturingHotkey || chordPendingFirstCode === null) return;
      if (e.code !== chordPendingFirstCode) return;
      const solo = soloBindingFromModifierCode(e.code);
      chordPendingFirstCode = null;
      if (solo) {
        applyParsedHotkey(solo);
      } else {
        listenNote.textContent = S.settingsHotkeyListening;
      }
    };
    shell.hotkeyCaptureListener = (e: KeyboardEvent) => {
      if (!capturingHotkey) return;
      e.preventDefault();
      e.stopImmediatePropagation();
      if (e.code === "Escape") {
        stopHotkeyCapture();
        return;
      }
      if (e.repeat) return;
      const parsed = parseHotkeyFromKeyboardEvent(e);
      if (!parsed) {
        listenNote.textContent = S.settingsHotkeyUnknown;
        listenNote.style.display = "block";
        return;
      }
      if (!chordPendingFirstCode && isModifierOnlyBinding(parsed)) {
        chordPendingFirstCode = e.code;
        listenNote.textContent = S.settingsHotkeyChordNext;
        listenNote.style.display = "block";
        return;
      }
      chordPendingFirstCode = null;
      applyParsedHotkey(parsed);
    };
    window.addEventListener("keydown", shell.hotkeyCaptureListener, true);
    window.addEventListener("keyup", shell.hotkeyKeyupListener, true);
    activeBtn.blur();
  }
  captureBtn.addEventListener("click", () => {
    startHotkeyCapture("record");
  });
  pasteCaptureBtn.addEventListener("click", () => {
    startHotkeyCapture("paste");
  });
  pasteClearBtn.addEventListener("click", () => {
    stopHotkeyCapture();
    mergeSettingsPatch({
      hotkey_paste_modifier: "",
      hotkey_paste_key: "",
    });
    void (async () => {
      try {
        await saveSettings();
        showHotkeyError("");
        refreshPasteDisplay();
      } catch {
        showHotkeyError(S.settingsHotkeySaveFailed);
      }
    })();
  });
  const onCaptureAbort = () => {
    if (capturingHotkey) stopHotkeyCapture();
  };
  window.addEventListener("blur", onCaptureAbort);
  window.addEventListener("hashchange", onCaptureAbort);
  hotkeyPageCleanup = () => {
    window.removeEventListener("blur", onCaptureAbort);
    window.removeEventListener("hashchange", onCaptureAbort);
    if (capturingHotkey) stopHotkeyCapture();
    else setEngineCapture(false);
  };
  const hkBody = el("div", "spc-card-body");
  hkBody.append(hkMain);
  const hkHead = el("div", "spc-card__head");
  const hkIcon = el("div", "spc-card__icon");
  hkIcon.innerHTML =
    '<svg class="spc-card__icon-svg" xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><rect x="2" y="7" width="20" height="11" rx="2" /><path d="M6 11h.01M10 11h.01M14 11h.01M18 11h.01M7 15h10" /></svg>';
  const hkTitleWrap = el("div", "spc-card__head-text");
  hkTitleWrap.append(el("div", "settings-card-title", S.settingsGeneralCardHotkey));
  hkHead.append(hkIcon, hkTitleWrap);
  const hkCard = el("div", "settings-card spc-hero settings-card-elevated");
  hkCard.append(hkHead, hkBody);

  // Privacy
  const privHead = el("div", "spc-card__head");
  const privIcon = el("div", "spc-card__icon");
  privIcon.innerHTML =
    '<svg class="spc-card__icon-svg" xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M12 22s8-4 8-10V5l-8-3-8 3v7c0 6 8 10 8 10z" /></svg>';
  const privTitleWrap = el("div", "spc-card__head-text");
  privTitleWrap.append(
    el("div", "settings-card-title", S.settingsGeneralCardPrivacy),
  );
  privHead.append(privIcon, privTitleWrap);
  const privCb = el("input") as HTMLInputElement;
  privCb.type = "checkbox";
  privCb.checked = !!shell.settingsCache.privacy_mode;
  const privLbl = el("label", "check-line gen-hero__toggle");
  privLbl.append(
    privCb,
    document.createTextNode(" " + S.settingsPrivacyMode),
  );
  privCb.addEventListener("change", async () => {
    mergeSettingsPatch({ privacy_mode: privCb.checked });
    await saveSettings();
  });
  const privBlock = el("div", "gen-privacy-block");
  privBlock.append(privLbl);
  const privBody = el("div", "spc-card-body");
  privBody.append(privBlock);
  const privCard = el("div", "settings-card spc-hero settings-card-elevated");
  privCard.append(privHead, privBody);

  const genStack = el("div", "settings-stack");
  genStack.append(hkCard, appCard, privCard);
  gated.append(genStack);
  const generalStack = el("div", "settings-stack");
  generalStack.append(accCard, gated);
  wrap.append(generalStack);
  container.append(wrap);
}

