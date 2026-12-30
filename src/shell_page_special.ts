import { S } from "./strings";
import { shell } from "./shell_state";
import {
  detachHotkeyCaptureListener,
  el,
  mergeSettingsPatch,
  saveSettings,
} from "./shell_helpers";

function formatSpecialCommandKeyLabel(k: string): string {
  const m: Record<string, string> = {
    backspace: "Backspace",
    enter: "Enter",
    tab: "Tab",
    space: "Space",
    escape: "Esc",
  };
  const l = k.toLowerCase();
  if (m[l]) return m[l];
  if (k.length === 1) return k.toUpperCase();
  return k.charAt(0).toUpperCase() + k.slice(1).toLowerCase();
}

function specialCommandTriggerPlaceholder(k: string): string {
  const m: Record<string, string> = {
    enter: S.cmdTriggerPlaceholderEnter,
    tab: S.cmdTriggerPlaceholderTab,
    backspace: S.cmdTriggerPlaceholderBackspace,
  };
  return m[k.toLowerCase()] ?? S.cmdTriggers;
}

export function renderSettingsSpecialCommands(container: HTMLElement) {
  detachHotkeyCaptureListener();
  container.innerHTML = "";
  const wrap = el("div", "panel spc-panel panel--settings-subpage");
  wrap.append(
    el("h1", "panel-title", S.settingsSpecialCommands),
    el("p", "settings-panel-lead", S.settingsSpecialCommandsPanelLead),
  );

  const gated = el("div", "settings-gated");
  if (!shell.accountSignedIn) gated.setAttribute("inert", "");

  const tbl = el("table", "data-table spc-table");
  const thead = el("thead");
  const hr = el("tr");
  hr.append(
    el("th", "spc-th", S.cmdKey),
    el("th", "spc-th spc-th--wide", S.cmdTriggers),
  );
  thead.append(hr);
  const tb = el("tbody");
  tbl.append(thead, tb);
  const cmds = (shell.settingsCache.special_commands as Record<string, string[]>) || {
    enter: ["エンターキー"],
    tab: ["タブキー"],
    backspace: ["バックキー"],
  };
  function row(k: string, triggers: string[]) {
    const tr = el("tr");
    const td0 = el("td", "spc-td spc-td--key");
    const kbd = el("kbd", "spc-kbd", formatSpecialCommandKeyLabel(k));
    kbd.title = k;
    td0.append(kbd);
    const td1 = el("td", "spc-td spc-td--triggers");
    const inp = el("input", "input spc-trigger-input") as HTMLInputElement;
    inp.setAttribute("aria-label", S.cmdTriggers);
    inp.setAttribute("spellcheck", "false");
    inp.setAttribute("autocomplete", "off");
    inp.placeholder = specialCommandTriggerPlaceholder(k);
    inp.value = triggers.join(", ");
    inp.addEventListener("change", async () => {
      const next = { ...cmds };
      next[k] = inp.value
        .split(",")
        .map((s) => s.trim())
        .filter(Boolean);
      mergeSettingsPatch({ special_commands: next });
      await saveSettings();
    });
    td1.append(inp);
    tr.append(td0, td1);
    return tr;
  }
  for (const k of Object.keys(cmds)) {
    tb.append(row(k, cmds[k] || []));
  }

  const cardHead = el("div", "spc-card__head");
  const iconWrap = el("div", "spc-card__icon");
  iconWrap.innerHTML =
    '<svg class="spc-card__icon-svg" xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><rect x="2" y="7" width="20" height="11" rx="2" /><path d="M6 11h.01M10 11h.01M14 11h.01M18 11h.01M7 15h10" /></svg>';
  const headText = el("div", "spc-card__head-text");
  headText.append(
    el("div", "settings-card-title", S.settingsSpecialCommandsCardTitle),
  );
  cardHead.append(iconWrap, headText);

  const tableWrap = el("div", "spc-table-wrap");
  tableWrap.append(tbl);

  const card = el("div", "settings-card spc-hero settings-card-elevated");
  card.append(cardHead, tableWrap);

  const stack = el("div", "settings-stack");
  stack.append(card);
  gated.append(stack);
  wrap.append(gated);
  container.append(wrap);
}
