import { getCurrentWindow, invoke, listen } from "./platform_api";
import { S } from "./strings";
import {
  ROUTE_SETTINGS_CUSTOM,
  ROUTE_SETTINGS_GENERAL,
  ROUTE_SETTINGS_MULTILINGUAL,
  ROUTE_SETTINGS_SPECIAL,
  ROUTE_SETTINGS_UPDATES,
  SHELL_NAV_REQUIRES_SIGNIN,
  shell,
} from "./shell_state";
import {
  el,
  loadAll,
  readData,
  routeFromHash,
  syncAccountSession,
} from "./shell_helpers";
import { setRequestRender } from "./shell_runtime";
import { renderSettingsGeneral } from "./shell_page_general";
import {
  bootstrapUpdateProgress,
  renderSettingsUpdates,
} from "./shell_page_updates";
import { renderSettingsMultilingual } from "./shell_page_multilingual";
import { renderSettingsSpecialCommands } from "./shell_page_special";
import { renderSettingsCustomInstructions } from "./shell_page_custom";
import { renderDictionary } from "./shell_page_dictionary";
import { renderHistory } from "./shell_page_history";

function buildLayout() {
  document.body.innerHTML = "";
  document.body.className = "shell-body";
  const root = el("div", "shell-root");
  const aside = el("aside", "shell-aside");
  const nav = el("nav", "shell-nav");
  const main = el("main", "shell-main");
  const content = el("div", "shell-content");
  const boot = document.createElement("div");
  boot.id = "voxera-boot-loading";
  boot.setAttribute(
    "style",
    "box-sizing:border-box;padding:1.5rem 1.25rem;color:#1a1a1a;background:#e2e4e8;font:14px/1.45 system-ui,sans-serif;border-radius:8px;max-width:32rem",
  );
  boot.innerHTML = `<strong>${S.settingsBootLoading}</strong><br />${S.settingsBootLoadingLead}`;
  content.append(boot);
  main.append(content);
  root.append(aside, main);
  document.body.append(root);

  function navBtn(key: string, label: string) {
    const b = el("button", "nav-btn", label);
    b.dataset.route = key;
    b.addEventListener("click", () => {
      window.location.hash = key;
      render();
    });
    return b;
  }

  nav.append(
    navBtn(ROUTE_SETTINGS_GENERAL, S.navGeneral),
    navBtn(ROUTE_SETTINGS_MULTILINGUAL, S.settingsMultilingualHub),
    navBtn(ROUTE_SETTINGS_SPECIAL, S.settingsSpecialCommands),
    navBtn(ROUTE_SETTINGS_CUSTOM, S.settingsInstructions),
    navBtn("dictionary", S.navDictionary),
    navBtn("history", S.navHistory),
    navBtn(ROUTE_SETTINGS_UPDATES, S.navUpdates),
  );
  aside.append(nav);
  return content;
}


async function render() {
  await loadAll(routeFromHash());
  const route = routeFromHash();
  if (!shell.accountSignedIn && SHELL_NAV_REQUIRES_SIGNIN.includes(route)) {
    window.location.hash = ROUTE_SETTINGS_GENERAL;
    return;
  }
  document.querySelectorAll(".nav-btn").forEach((b) => {
    const btn = b as HTMLButtonElement;
    const key = (btn.dataset.route || "").trim();
    const on = key === route;
    btn.classList.toggle("active", on);
    const navLocked =
      !shell.accountSignedIn && SHELL_NAV_REQUIRES_SIGNIN.includes(key);
    btn.disabled = navLocked;
    btn.title = navLocked ? S.navSignInRequired : "";
  });
  if (route === ROUTE_SETTINGS_GENERAL) renderSettingsGeneral(shell.contentRoot);
  else if (route === ROUTE_SETTINGS_MULTILINGUAL)
    renderSettingsMultilingual(shell.contentRoot);
  else if (route === ROUTE_SETTINGS_SPECIAL)
    renderSettingsSpecialCommands(shell.contentRoot);
  else if (route === ROUTE_SETTINGS_CUSTOM)
    renderSettingsCustomInstructions(shell.contentRoot);
  else if (route === ROUTE_SETTINGS_UPDATES) renderSettingsUpdates(shell.contentRoot);
  else if (route === "dictionary") renderDictionary(shell.contentRoot);
  else renderHistory(shell.contentRoot);
}

function showInitFailure(err: unknown) {
  const msg = err instanceof Error ? err.message : String(err);
  document.body.innerHTML = "";
  document.body.className = "shell-body";
  const box = document.createElement("div");
  box.setAttribute("style", "padding:24px;max-width:560px;font-family:system-ui,sans-serif;");
  const h = document.createElement("h1");
  h.textContent = "Voxera を起動できませんでした";
  const p = document.createElement("p");
  p.textContent =
    "設定 UI を読み込めませんでした（多くの場合、エンジンが応答していない、または IPC がブロックされています）。詳細:";
  const pre = document.createElement("pre");
  pre.setAttribute(
    "style",
    "white-space:pre-wrap;background:#f4f4f4;padding:12px;border-radius:8px;font-size:13px;",
  );
  pre.textContent = msg;
  box.append(h, p, pre);
  document.body.append(box);
}

setRequestRender(render);

async function init() {
  try {
    shell.contentRoot = buildLayout();
    const acctGate = (await readData("account")) as {
      session_token?: string;
    } | null;
    if (!acctGate?.session_token?.trim()) {
      window.location.hash = "settings";
    }
    await render();
    void bootstrapUpdateProgress();
    window.addEventListener("hashchange", () => void render());

    listen<Record<string, unknown>>("voxera-engine", (ev) => {
      const p = ev.payload;
      if (p.event === "open_route" && typeof p.route === "string") {
        window.location.hash = p.route;
        void getCurrentWindow().show();
        void getCurrentWindow().setFocus();
      }
      if (p.event === "history_changed") {
        if (routeFromHash() === "history") void render();
      }
    }).catch(console.error);

    listen("voxera-data-changed", () => {
      void render();
    }).catch(console.error);

    window.addEventListener("blur", () => {
      if (shell.checkoutReturnPending) shell.checkoutBlurredSinceOpen = true;
    });

    window.addEventListener("focus", () => {
      void (async () => {
        if (shell.checkoutReturnPending && shell.checkoutBlurredSinceOpen) {
          shell.checkoutReturnPending = false;
          shell.checkoutBlurredSinceOpen = false;
          try {
            await invoke("restart_settings_window");
          } catch (e) {
            console.error(e);
          }
          return;
        }
        const acct = (await readData("account")) as {
          session_token?: string;
        } | null;
        if (!acct?.session_token?.trim()) return;
        await syncAccountSession();
      })();
    });
  } catch (e) {
    console.error(e);
    showInitFailure(e);
  }
}

void init();
