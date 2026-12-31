import { invoke, listen } from "./platform_api";
import { S } from "./strings";
import {
  idleUpdateInstallUi,
  shell,
  type UpdateInstallUi,
} from "./shell_state";
import {
  detachHotkeyCaptureListener,
  el,
  engineCmd,
  mergeSettingsPatch,
  saveSettings,
} from "./shell_helpers";

type UpdateStatusPayload = {
  opId?: string;
  phase?: string;
  written?: number;
  total?: number;
  error?: string;
  fromVersion?: string;
  toVersion?: string;
};

let updateStatusUnlisten: (() => void) | null = null;
let updateStatusListenPromise: Promise<void> | null = null;
let updateAckListenStarted = false;

async function ackUpdateRender(opId: string) {
  await new Promise<void>((resolve) => {
    requestAnimationFrame(() => {
      requestAnimationFrame(() => resolve());
    });
  });
  try {
    await invoke("update_render_ack", { opId });
  } catch {
    /* timeout on main is enough */
  }
}

function applyUpdateUiToDom(ui: UpdateInstallUi) {
  const chk = document.getElementById(
    "settings-update-btn",
  ) as HTMLButtonElement | null;
  const status = document.getElementById("settings-update-status");
  if (!chk) return;

  const busy = ui.running || ui.phase === "checking";
  chk.disabled = busy;
  chk.classList.remove("btn--progress", "is-indeterminate", "is-error");
  chk.style.removeProperty("--progress");

  if (ui.phase === "idle") {
    chk.textContent = S.settingsCheckUpdate;
    if (status) {
      status.hidden = true;
      status.textContent = "";
      status.classList.remove("is-error");
    }
    return;
  }

  if (ui.phase === "completed") {
    chk.disabled = false;
    chk.textContent = ui.label || S.settingsUpdateCompleted;
    if (status) {
      status.hidden = false;
      status.classList.remove("is-error");
      status.textContent = ui.label || S.settingsUpdateCompleted;
    }
    return;
  }

  if (ui.phase === "error") {
    chk.disabled = false;
    chk.classList.add("btn--progress", "is-error");
    chk.textContent = ui.label || S.settingsUpdateFailed;
    if (status) {
      status.hidden = false;
      status.classList.add("is-error");
      status.textContent = ui.label || S.settingsUpdateFailed;
    }
    return;
  }

  chk.classList.add("btn--progress");
  if (ui.progressPct == null) {
    chk.classList.add("is-indeterminate");
    chk.style.setProperty("--progress", "100%");
  } else {
    chk.style.setProperty(
      "--progress",
      `${Math.max(0, Math.min(100, ui.progressPct))}%`,
    );
  }
  chk.textContent = ui.label;
  if (status) {
    status.hidden = false;
    status.classList.remove("is-error");
    status.textContent = ui.label;
  }
}

function setUpdateUi(patch: Partial<UpdateInstallUi>) {
  shell.updateInstallUi = { ...shell.updateInstallUi, ...patch };
  applyUpdateUiToDom(shell.updateInstallUi);
}

function downloadingLabel(written: number, total: number): {
  label: string;
  progressPct: number | null;
} {
  const mb = (written / (1024 * 1024)).toFixed(1);
  if (total > 0) {
    const pct = Math.min(100, Math.round((written / total) * 100));
    const tmb = (total / (1024 * 1024)).toFixed(1);
    return {
      label: S.settingsUpdateDownloading
        .replace("{pct}", String(pct))
        .replace("{mb}", mb)
        .replace("{tmb}", tmb),
      progressPct: pct,
    };
  }
  return {
    label: S.settingsUpdateDownloadingNoTotal.replace("{mb}", mb),
    progressPct: null,
  };
}

function applyUpdateStatusPayload(payload: UpdateStatusPayload | undefined) {
  if (!payload) return;
  const opId = String(payload.opId || shell.updateInstallUi.opId || "");
  if (payload.phase === "preparing") {
    setUpdateUi({
      running: true,
      phase: "preparing",
      label: S.settingsUpdatePreparing,
      progressPct: null,
      error: "",
      opId,
    });
    void ackUpdateRender(opId);
    return;
  }
  if (payload.phase === "downloading") {
    const next = downloadingLabel(
      Number(payload.written ?? 0),
      Number(payload.total ?? 0),
    );
    setUpdateUi({
      running: true,
      phase: "downloading",
      label: next.label,
      progressPct: next.progressPct,
      error: "",
      opId,
    });
    return;
  }
  if (payload.phase === "verifying") {
    setUpdateUi({
      running: true,
      phase: "verifying",
      label: S.settingsUpdateVerifying,
      progressPct: null,
      error: "",
      opId,
    });
    return;
  }
  if (payload.phase === "restarting" || payload.phase === "launching") {
    setUpdateUi({
      running: true,
      phase: "restarting",
      label: S.settingsUpdateRestarting,
      progressPct: null,
      error: "",
      opId,
    });
    void ackUpdateRender(opId);
    return;
  }
  if (payload.phase === "completed") {
    setUpdateUi({
      running: false,
      phase: "completed",
      label: S.settingsUpdateCompleted,
      progressPct: 100,
      error: "",
      opId,
    });
    return;
  }
  if (payload.phase === "error") {
    const msg = `${S.settingsUpdateFailed}: ${payload.error || ""}`.trim();
    setUpdateUi({
      running: false,
      phase: "error",
      label: msg,
      progressPct: null,
      error: payload.error || "",
      opId,
    });
  }
}

async function refreshUpdateSnapshot() {
  try {
    const snap = (await invoke("update_status_snapshot")) as UpdateStatusPayload;
    if (snap && snap.phase && snap.phase !== "idle") {
      applyUpdateStatusPayload(snap);
    }
  } catch {
    /* renderer without desktop bridge */
  }
}

async function ensureUpdateStatusListen() {
  if (updateStatusUnlisten) {
    await refreshUpdateSnapshot();
    return;
  }
  if (updateStatusListenPromise) {
    try {
      await updateStatusListenPromise;
    } catch {
      updateStatusListenPromise = null;
      updateStatusUnlisten = null;
    }
    if (updateStatusUnlisten) {
      await refreshUpdateSnapshot();
      return;
    }
  }
  updateStatusListenPromise = listen<UpdateStatusPayload>(
    "voxera-update-status",
    ({ payload }) => {
      applyUpdateStatusPayload(payload);
    },
  )
    .then((unlisten) => {
      updateStatusUnlisten = unlisten;
    })
    .catch((err) => {
      updateStatusListenPromise = null;
      updateStatusUnlisten = null;
      throw err;
    });
  await updateStatusListenPromise;
  await refreshUpdateSnapshot();
}

export async function bootstrapUpdateProgress() {
  if (!updateAckListenStarted) {
    updateAckListenStarted = true;
  }
  try {
    await ensureUpdateStatusListen();
  } catch {
    updateStatusListenPromise = null;
  }
}

export function renderSettingsUpdates(container: HTMLElement) {
  detachHotkeyCaptureListener();
  container.innerHTML = "";
  const wrap = el("div", "panel spc-panel panel--settings-subpage");
  wrap.append(
    el("h1", "panel-title", S.navUpdates),
    el("p", "settings-panel-lead", S.settingsUpdatesPanelLead),
  );

  const headU = el("div", "spc-card__head");
  const iconU = el("div", "spc-card__icon");
  iconU.innerHTML =
    '<svg class="spc-card__icon-svg" xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M21 16V8a2 2 0 0 0-1-1.73l-7-4a2 2 0 0 0-2 0l-7 4A2 2 0 0 0 3 8v8a2 2 0 0 0 1 1.73l7 4a2 2 0 0 0 2 0l7-4A2 2 0 0 0 21 16z" /><path d="M3.27 6.96L12 12.01l8.73-5.05" /><path d="M12 22.08V12" /></svg>';
  const headTextU = el("div", "spc-card__head-text");
  headTextU.append(el("div", "settings-card-title", S.settingsUpdatesCardTitle));
  headU.append(iconU, headTextU);

  const upBody = el("div", "spc-card-body spc-card-body--updates");
  const upLbl = el("label", "check-line");
  const upCb = el("input") as HTMLInputElement;
  upCb.type = "checkbox";
  upCb.checked = shell.settingsCache.auto_update_check !== false;
  upLbl.append(upCb, document.createTextNode(" " + S.settingsAutoUpdate));
  upCb.addEventListener("change", async () => {
    mergeSettingsPatch({ auto_update_check: upCb.checked });
    await saveSettings();
  });
  const ver = el("p", "muted spc-updates-version");
  invoke<string>("app_version").then((v) => {
    ver.textContent = `Version ${v}`;
  });
  const chk = el("button", "btn secondary", S.settingsCheckUpdate) as HTMLButtonElement;
  chk.id = "settings-update-btn";
  const status = el("p", "spc-updates-status");
  status.id = "settings-update-status";
  status.hidden = true;
  status.setAttribute("role", "status");
  status.setAttribute("aria-live", "polite");
  status.title = S.settingsUpdateStatusLead;

  const isWindows = (() => {
    const ua = navigator.userAgent || "";
    const plat = (navigator as Navigator & { platform?: string }).platform ?? "";
    return /Win/i.test(plat) || /Windows/i.test(ua);
  })();

  chk.addEventListener("click", async () => {
    if (
      shell.updateInstallUi.running ||
      shell.updateInstallUi.phase === "checking"
    ) {
      return;
    }
    setUpdateUi({
      running: true,
      phase: "checking",
      label: S.settingsCheckUpdateChecking,
      progressPct: null,
      error: "",
    });
    chk.disabled = true;
    try {
      const d = (await engineCmd("check_update", 30_000)) as Record<
        string,
        unknown
      >;
      const has = d?.has_update as boolean;
      const nv = d?.version as string;
      const pu = d?.primary_url as string;
      const gh = d?.github_url as string;
      const notes = d?.release_notes as string;
      const err = d?.error as string;
      if (err && !has) {
        const msg = `${S.settingsCheckUpdateFail}: ${err}`;
        setUpdateUi({
          running: false,
          phase: "error",
          label: msg,
          progressPct: null,
          error: err,
        });
        alert(msg);
        return;
      }
      if (!has) {
        alert(S.settingsCheckUpdateUpToDate.replace("{version}", nv || ""));
        shell.updateInstallUi = idleUpdateInstallUi();
        applyUpdateUiToDom(shell.updateInstallUi);
        return;
      }

      // Windows のパッケージ実行時のみサイレント自動更新が使える（pu は GitHub Setup EXE）。
      // 開発環境などではリリースページをブラウザで開く。
      if (isWindows && pu && /\.exe$/i.test(pu)) {
        const ok = (await invoke("update_confirm_dialog", {
          version: nv,
          notes: notes || "",
        })) as boolean;
        if (!ok) {
          shell.updateInstallUi = idleUpdateInstallUi();
          applyUpdateUiToDom(shell.updateInstallUi);
          return;
        }

        setUpdateUi({
          running: true,
          phase: "preparing",
          label: S.settingsUpdatePreparing,
          progressPct: null,
          error: "",
        });
        await ensureUpdateStatusListen();
        void ackUpdateRender(shell.updateInstallUi.opId);

        try {
          await invoke("update_install", { url: pu, version: nv });
          // 成功時は app.quit() までボタンを無効のまま残す。
          if (shell.updateInstallUi.phase !== "error") {
            setUpdateUi({
              running: true,
              phase: "restarting",
              label: S.settingsUpdateRestarting,
              progressPct: null,
              error: "",
            });
          }
        } catch (e) {
          const msgText = e instanceof Error ? e.message : String(e);
          const msg = `${S.settingsUpdateFailed}: ${msgText}`;
          setUpdateUi({
            running: false,
            phase: "error",
            label: msg,
            progressPct: null,
            error: msgText,
          });
          alert(msg);
        }
        return;
      }

      // 非 Windows / 非パッケージ環境のフォールバック
      const open = pu || gh;
      if (open && confirm(`Update available: v${nv}. Open release page?`)) {
        await invoke("open_external_url", { url: open });
      }
      shell.updateInstallUi = idleUpdateInstallUi();
      applyUpdateUiToDom(shell.updateInstallUi);
    } catch (e) {
      const msg = `${S.settingsCheckUpdateFail}: ${e}`;
      setUpdateUi({
        running: false,
        phase: "error",
        label: msg,
        progressPct: null,
        error: String(e),
      });
      alert(msg);
    }
  });
  upBody.append(upLbl, ver, chk, status);
  const upCard = el("div", "settings-card spc-hero settings-card-elevated");
  upCard.append(headU, upBody);
  const stackU = el("div", "settings-stack");
  stackU.append(upCard);
  wrap.append(stackU);
  container.append(wrap);

  applyUpdateUiToDom(shell.updateInstallUi);
  void ensureUpdateStatusListen();
}
