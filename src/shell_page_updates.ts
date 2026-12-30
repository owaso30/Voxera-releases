import { invoke, listen } from "./platform_api";
import { S } from "./strings";
import { shell } from "./shell_state";
import {
  detachHotkeyCaptureListener,
  el,
  engineCmd,
  mergeSettingsPatch,
  saveSettings,
} from "./shell_helpers";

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

  // 進捗バー状態をリセットして通常ボタンに戻す
  const resetProgress = () => {
    chk.classList.remove("btn--progress", "is-indeterminate", "is-error");
    chk.style.removeProperty("--progress");
  };
  const setProgressPct = (pct: number) => {
    chk.classList.add("btn--progress");
    chk.classList.remove("is-indeterminate", "is-error");
    chk.style.setProperty("--progress", `${Math.max(0, Math.min(100, pct))}%`);
  };
  const setIndeterminate = () => {
    chk.classList.add("btn--progress", "is-indeterminate");
    chk.classList.remove("is-error");
    chk.style.setProperty("--progress", "100%");
  };

  const isWindows = (() => {
    const ua = navigator.userAgent || "";
    const plat = (navigator as Navigator & { platform?: string }).platform ?? "";
    return /Win/i.test(plat) || /Windows/i.test(ua);
  })();

  chk.addEventListener("click", async () => {
    const originalLabel = chk.textContent ?? S.settingsCheckUpdate;
    chk.disabled = true;
    chk.textContent = S.settingsCheckUpdateChecking;
    resetProgress();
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
        alert(`${S.settingsCheckUpdateFail}: ${err}`);
        return;
      }
      if (!has) {
        alert(S.settingsCheckUpdateUpToDate.replace("{version}", nv || ""));
        return;
      }

      // Windows のパッケージ実行時のみサイレント自動更新が使える（pu は GitHub Setup EXE）。
      // 開発環境などではリリースページをブラウザで開く。
      if (isWindows && pu && /\.exe$/i.test(pu)) {
        const ok = (await invoke("update_confirm_dialog", {
          version: nv,
          notes: notes || "",
        })) as boolean;
        if (!ok) return;

        setIndeterminate();
        chk.textContent = S.settingsUpdateStarting;

        const unlisten = await listen<{
          phase?: string;
          written?: number;
          total?: number;
          error?: string;
        }>("voxera-update-status", ({ payload }) => {
          if (!payload) return;
          if (payload.phase === "downloading") {
            const written = Number(payload.written ?? 0);
            const total = Number(payload.total ?? 0);
            const mb = (written / (1024 * 1024)).toFixed(1);
            if (total > 0) {
              const pct = Math.min(100, Math.round((written / total) * 100));
              const tmb = (total / (1024 * 1024)).toFixed(1);
              setProgressPct(pct);
              chk.textContent = S.settingsUpdateDownloading
                .replace("{pct}", String(pct))
                .replace("{mb}", mb)
                .replace("{tmb}", tmb);
            } else {
              setIndeterminate();
              chk.textContent = S.settingsUpdateDownloadingNoTotal.replace(
                "{mb}",
                mb,
              );
            }
          } else if (payload.phase === "verifying") {
            setIndeterminate();
            chk.textContent = S.settingsUpdateVerifying;
          } else if (payload.phase === "launching") {
            setIndeterminate();
            chk.textContent = S.settingsUpdateLaunching;
          } else if (payload.phase === "error") {
            chk.classList.add("btn--progress", "is-error");
            chk.classList.remove("is-indeterminate");
            chk.textContent = `${S.settingsUpdateFailed}: ${payload.error || ""}`;
          }
        });

        try {
          await invoke("update_install", { url: pu, version: nv });
          // ここまで来た時点で app.quit() が呼ばれているはず。表示は念のため。
        } catch (e) {
          const msg = e instanceof Error ? e.message : String(e);
          chk.classList.add("btn--progress", "is-error");
          chk.classList.remove("is-indeterminate");
          chk.textContent = `${S.settingsUpdateFailed}: ${msg}`;
          alert(`${S.settingsUpdateFailed}: ${msg}`);
        } finally {
          unlisten();
        }
        return;
      }

      // 非 Windows / 非パッケージ環境のフォールバック
      const open = pu || gh;
      if (open && confirm(`Update available: v${nv}. Open release page?`)) {
        await invoke("open_external_url", { url: open });
      }
    } catch (e) {
      alert(`${S.settingsCheckUpdateFail}: ${e}`);
    } finally {
      chk.disabled = false;
      // エラー表示中はラベルを戻さず、ユーザーが状況確認できるよう残す
      if (!chk.classList.contains("is-error")) {
        chk.textContent = originalLabel;
        resetProgress();
      }
    }
  });
  upBody.append(upLbl, ver, chk);
  const upCard = el("div", "settings-card spc-hero settings-card-elevated");
  upCard.append(headU, upBody);
  const stackU = el("div", "settings-stack");
  stackU.append(upCard);
  wrap.append(stackU);
  container.append(wrap);
}

