import { S } from "./strings";
import { shell } from "./shell_state";
import { el, saveDictionary } from "./shell_helpers";

export function renderDictionary(container: HTMLElement) {
  container.innerHTML = "";
  if (!shell.accountSignedIn) {
    const wrap = el("div", "panel spc-panel panel--settings-subpage");
    wrap.append(
      el("h1", "panel-title", S.navDictionary),
      el("p", "hint", S.settingsLockedHint),
    );
    container.append(wrap);
    return;
  }
  const wrap = el("div", "panel spc-panel panel--settings-subpage");
  wrap.append(
    el("h1", "panel-title", S.navDictionary),
    el("p", "settings-panel-lead", S.dictIntro.replace("{max}", "800")),
  );

  const headDict = el("div", "spc-card__head");
  const iconDict = el("div", "spc-card__icon");
  iconDict.innerHTML =
    '<svg class="spc-card__icon-svg" xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M2 3h6a4 4 0 0 1 4 4v14a3 3 0 0 0-3-3H2z" /><path d="M22 3h-6a4 4 0 0 0-4 4v14a3 3 0 0 1 3-3h7z" /><path d="M8 12h.01M12 12h.01M16 12h.01" /></svg>';
  const headTextDict = el("div", "spc-card__head-text");
  headTextDict.append(
    el("div", "settings-card-title", S.settingsDictionaryCardTitle),
  );
  headDict.append(iconDict, headTextDict);

  const bodyDict = el("div", "spc-card-body spc-card-body--dict");
  const statsEl = el("div", "dict-stats");
  const inp = el("input", "input dict-input-grow") as HTMLInputElement;
  inp.placeholder = S.dictPlaceholder;
  inp.setAttribute("autocomplete", "off");
  const add = el("button", "btn primary dict-add-btn", S.dictAdd);
  const addRow = el("div", "dict-add-row");
  addRow.append(inp, add);

  const list = el("div", "dict-list");
  const listScroll = el("div", "dict-list-scroll");
  listScroll.append(list);

  function refreshStats() {
    statsEl.replaceChildren();
    statsEl.append(
      el(
        "div",
        "dict-stat-pill",
        S.dictCount
          .replace("{count}", String(shell.dictWords.length))
          .replace("{max}", "800"),
      ),
    );
  }

  function appendWordRow(x: string) {
    const row = el("div", "dict-row");
    const wordEl = el("span", "dict-word", x);
    row.append(wordEl);
    const tools = el("div", "dict-row-tools");
    const rm = el("button", "btn dict-remove-btn");
    rm.type = "button";
    rm.setAttribute("aria-label", S.dictRemoveWord);
    rm.append(document.createTextNode("×"));
    rm.addEventListener("click", async () => {
      shell.dictWords = shell.dictWords.filter((y) => y !== x);
      shell.dictActiveWords = shell.dictActiveWords.filter((y) => y !== x);
      await saveDictionary();
      renderDictionary(container);
    });
    tools.append(rm);
    row.append(tools);
    list.append(row);
  }

  function renderListBody() {
    list.replaceChildren();
    if (shell.dictWords.length === 0) {
      list.append(el("p", "dict-empty", S.dictEmpty));
      return;
    }
    for (const x of shell.dictWords) appendWordRow(x);
  }

  refreshStats();
  add.addEventListener("click", async () => {
    const w = inp.value.trim();
    if (!w) return;
    if (shell.dictWords.length >= 800) {
      alert("Maximum 800 words.");
      return;
    }
    if (!shell.dictWords.includes(w)) {
      shell.dictWords.push(w);
      shell.dictActiveWords = [...shell.dictWords];
    }
    inp.value = "";
    await saveDictionary();
    refreshStats();
    renderListBody();
  });
  inp.addEventListener("keydown", (ev) => {
    if (ev.key === "Enter") {
      ev.preventDefault();
      add.click();
    }
  });

  renderListBody();
  bodyDict.append(statsEl, addRow, listScroll);
  const cardDict = el("div", "settings-card spc-hero settings-card-elevated");
  cardDict.append(headDict, bodyDict);
  const stackDict = el("div", "settings-stack");
  stackDict.append(cardDict);
  wrap.append(stackDict);
  container.append(wrap);
}
