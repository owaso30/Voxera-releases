import { S } from "./strings";
import {
  LEGACY_MULTILINGUAL_REGISTER,
  MULTILINGUAL_REGISTER_KEYS,
  shell,
  type MultilingualRegisterId,
} from "./shell_state";
import {
  detachHotkeyCaptureListener,
  el,
  fillLanguageSelect,
  isUiLanguageCode,
  mergeSettingsPatch,
  saveSettings,
} from "./shell_helpers";

export function renderSettingsMultilingual(container: HTMLElement) {
  detachHotkeyCaptureListener();
  container.innerHTML = "";
  const wrap = el("div", "panel spc-panel panel--settings-subpage");
  wrap.append(
    el("h1", "panel-title", S.settingsMultilingualHub),
    el("p", "settings-panel-lead", S.settingsMultilingualPanelLead),
  );

  const gated = el("div", "settings-gated");
  if (!shell.accountSignedIn) gated.setAttribute("inert", "");

  const featureIcon = el("div", "spc-card__icon");
  featureIcon.innerHTML =
    '<svg class="spc-card__icon-svg" xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M12 21a9 9 0 100-18 9 9 0 000 18z" /><path d="M2.4 9h19.2M2.4 15h19.2" /><path d="M12 3a15.3 15.3 0 010 18M12 3a15.3 15.3 0 000 18" /></svg>';
  const featureHeadText = el("div", "spc-card__head-text");
  featureHeadText.append(
    el("div", "settings-card-title", S.settingsMultilingualCardFeature),
  );
  const featureHead = el("div", "spc-card__head");
  featureHead.append(featureIcon, featureHeadText);

  const hubCb = el("input") as HTMLInputElement;
  hubCb.type = "checkbox";
  hubCb.checked = !!shell.settingsCache.multilingual_hub_enabled;
  const hubLbl = el("label", "check-line gen-hero__toggle mhub-hero__toggle");
  hubLbl.append(
    hubCb,
    document.createTextNode(" " + S.settingsMultilingualHubEnable),
  );

  const featureBody = el("div", "spc-card-body");
  featureBody.append(
    hubLbl,
    el("p", "hint small spc-hero__hint", S.settingsMultilingualHint),
  );
  const featureCard = el("div", "settings-card spc-hero settings-card-elevated");
  featureCard.append(featureHead, featureBody);

  const tgtSel = el("select", "input input-block") as HTMLSelectElement;
  fillLanguageSelect(tgtSel);
  {
    const v = (shell.settingsCache.multilingual_target_language as string) || "en";
    tgtSel.value = isUiLanguageCode(v) ? v : "en";
  }
  const regSel = el("select", "input input-block") as HTMLSelectElement;
  for (const [val, sk] of MULTILINGUAL_REGISTER_KEYS) {
    const opt = el("option", undefined, S[sk as keyof typeof S]) as HTMLOptionElement;
    opt.value = val;
    regSel.append(opt);
  }
  {
    const rv = (shell.settingsCache.multilingual_register as string) || "neutral";
    const migrated =
      LEGACY_MULTILINGUAL_REGISTER[rv] ?? rv;
    const allowed = MULTILINGUAL_REGISTER_KEYS.map((x) => x[0]) as MultilingualRegisterId[];
    const pick: MultilingualRegisterId = allowed.includes(migrated as MultilingualRegisterId)
      ? (migrated as MultilingualRegisterId)
      : "neutral";
    regSel.value = pick;
  }

  const outIcon = el("div", "spc-card__icon");
  outIcon.innerHTML =
    '<svg class="spc-card__icon-svg" xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M3 3h7v7H3zM14 3h7v7h-7zM14 14h7v7h-7zM3 14h7v7H3z" /></svg>';
  const outHeadText = el("div", "spc-card__head-text");
  outHeadText.append(
    el("div", "settings-card-title", S.settingsMultilingualFormatCard),
  );
  const outHead = el("div", "spc-card__head");
  outHead.append(outIcon, outHeadText);
  const outBody = el("div", "spc-card-body");
  const fieldTgt = el("div", "field");
  fieldTgt.append(
    el("span", "field-label", S.settingsMultilingualTarget),
    tgtSel,
  );
  const fieldReg = el("div", "field");
  fieldReg.append(
    el("span", "field-label", S.settingsMultilingualRegister),
    regSel,
  );
  outBody.append(fieldTgt, fieldReg);
  const outCard = el("div", "settings-card spc-hero settings-card-elevated");
  outCard.append(outHead, outBody);

  function syncMhubFormatBlockEnabled() {
    const on = hubCb.checked;
    if (on) {
      outCard.removeAttribute("inert");
    } else {
      outCard.setAttribute("inert", "");
    }
    outCard.classList.toggle("mhub-format-card--disabled", !on);
    tgtSel.disabled = !on;
    regSel.disabled = !on;
  }
  syncMhubFormatBlockEnabled();

  const stack = el("div", "settings-stack");
  stack.append(featureCard, outCard);
  gated.append(stack);

  hubCb.addEventListener("change", async () => {
    syncMhubFormatBlockEnabled();
    mergeSettingsPatch({ multilingual_hub_enabled: hubCb.checked });
    await saveSettings();
  });
  tgtSel.addEventListener("change", async () => {
    mergeSettingsPatch({ multilingual_target_language: tgtSel.value });
    await saveSettings();
  });
  regSel.addEventListener("change", async () => {
    mergeSettingsPatch({ multilingual_register: regSel.value });
    await saveSettings();
  });

  wrap.append(gated);
  container.append(wrap);
}
