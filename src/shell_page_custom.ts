import { S } from "./strings";
import { shell } from "./shell_state";
import {
  detachHotkeyCaptureListener,
  el,
  mergeSettingsPatch,
  saveInstructions,
  saveSettings,
} from "./shell_helpers";

export function renderSettingsCustomInstructions(container: HTMLElement) {
  detachHotkeyCaptureListener();
  container.innerHTML = "";
  const wrap = el("div", "panel spc-panel panel--settings-subpage");
  wrap.append(
    el("h1", "panel-title", S.settingsInstructions),
    el("p", "settings-panel-lead", S.settingsInstructionsHint),
  );

  const gated = el("div", "settings-gated");
  if (!shell.accountSignedIn) gated.setAttribute("inert", "");

  const headPreset = el("div", "spc-card__head");
  const iconPreset = el("div", "spc-card__icon");
  iconPreset.innerHTML =
    '<svg class="spc-card__icon-svg" xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M14.5 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V7.5L14.5 2z" /><path d="M14 2v6h6" /><path d="M8 13h8M8 17h4M8 9h1" /></svg>';
  const headTextPreset = el("div", "spc-card__head-text");
  headTextPreset.append(
    el("div", "settings-card-title", S.settingsActivePreset),
  );
  headPreset.append(iconPreset, headTextPreset);

  const bodyPreset = el("div", "spc-card-body");
  bodyPreset.append(
    el("p", "settings-card-subtitle", S.settingsSelectInstruction),
  );

  const selInst = el("select", "input input-block") as HTMLSelectElement;
  selInst.append(
    el("option", undefined, S.settingsNoInstruction) as HTMLOptionElement,
  );
  (selInst.firstChild as HTMLOptionElement).value = "";

  const previewPre = el("pre", "ci-preview");
  previewPre.textContent = "—";

  const delInst = el("button", "btn danger", S.settingsDelete);

  function updateInstructionPreview() {
    const t = selInst.value;
    const item = (shell.instructionsDoc.global || []).find(
      (x) => (x.title || "") === t,
    );
    const body = item?.instruction?.trim();
    previewPre.textContent = body || "—";
    previewPre.classList.toggle("ci-preview--empty", !body);
  }

  function updatePresetDeleteState() {
    delInst.disabled = !selInst.value;
  }

  function rebuildInstCombo() {
    while (selInst.options.length > 1) selInst.remove(1);
    for (const item of shell.instructionsDoc.global || []) {
      const t = item.title || "";
      if (!t) continue;
      const o = el("option", undefined, t) as HTMLOptionElement;
      o.value = t;
      selInst.append(o);
    }
    const cur = (shell.settingsCache.selected_custom_instruction as string) || "";
    selInst.value = cur;
    updateInstructionPreview();
    updatePresetDeleteState();
  }
  delInst.addEventListener("click", async () => {
    const t = selInst.value;
    if (!t) return;
    shell.instructionsDoc.global = (shell.instructionsDoc.global || []).filter(
      (x) => x.title !== t,
    );
    if ((shell.settingsCache.selected_custom_instruction as string) === t) {
      mergeSettingsPatch({ selected_custom_instruction: null });
    }
    await saveInstructions();
    await saveSettings();
    rebuildInstCombo();
  });

  rebuildInstCombo();

  selInst.addEventListener("change", async () => {
    mergeSettingsPatch({
      selected_custom_instruction: selInst.value || null,
    });
    await saveSettings();
    updateInstructionPreview();
    updatePresetDeleteState();
  });

  const previewBlock = el("div", "ci-preview-block");
  previewBlock.append(
    el("span", "field-label", S.settingsInstructionPreview),
    previewPre,
  );
  const presetActions = el("div", "ci-preset-actions");
  presetActions.append(delInst);
  presetActions.append(el("p", "settings-card-footnote", S.settingsDeleteHint));
  bodyPreset.append(selInst, previewBlock, presetActions);

  const cardPreset = el("div", "settings-card spc-hero settings-card-elevated");
  cardPreset.append(headPreset, bodyPreset);

  const openModalBtn = el("button", "btn primary", S.settingsNewInstructionCta);
  openModalBtn.type = "button";
  const headAdd = el("div", "spc-card__head");
  const iconAdd = el("div", "spc-card__icon");
  iconAdd.innerHTML =
    '<svg class="spc-card__icon-svg" xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><circle cx="12" cy="12" r="9" /><path d="M12 8v8M8 12h8" /></svg>';
  const headTextAdd = el("div", "spc-card__head-text");
  headTextAdd.append(
    el("div", "settings-card-title", S.settingsNewInstructionCard),
  );
  headAdd.append(iconAdd, headTextAdd);
  const bodyAdd = el("div", "spc-card-body");
  bodyAdd.append(
    el("p", "settings-card-subtitle", S.settingsNewInstructionHelp),
    openModalBtn,
  );
  const cardAdd = el(
    "div",
    "settings-card spc-hero settings-card-elevated ci-add-card",
  );
  cardAdd.append(headAdd, bodyAdd);
  const stack = el("div", "settings-stack");
  stack.append(cardPreset, cardAdd);
  gated.append(stack);
  wrap.append(gated);

  const titleInp = el("input", "input input-block") as HTMLInputElement;
  titleInp.placeholder = S.settingsInstructionTitlePh;
  titleInp.autocomplete = "off";
  const fieldName = el("div", "field");
  fieldName.append(
    el("span", "field-label", S.settingsInstructionFieldName),
    titleInp,
  );
  const bodyInp = el("textarea", "input input-block ci-textarea");
  bodyInp.placeholder = S.settingsInstructionBodyPh;
  const fieldBody = el("div", "field");
  fieldBody.append(
    el("span", "field-label", S.settingsInstructionFieldBody),
    bodyInp,
  );
  const addInst = el("button", "btn primary", S.settingsAdd);
  addInst.type = "button";
  const cancelModal = el("button", "btn secondary", S.settingsHotkeyCancel);
  cancelModal.type = "button";
  const modalFooter = el("div", "ci-modal__footer");
  modalFooter.append(cancelModal, addInst);
  const modalBody = el("div", "ci-modal__body");
  modalBody.append(fieldName, fieldBody);
  const modalTitle = el("h2", "ci-modal__title", S.settingsInstructionModalTitle);
  const modalHeader = el("div", "ci-modal__header");
  modalHeader.append(modalTitle);
  const modal = el("div", "ci-modal");
  modal.setAttribute("role", "dialog");
  modal.setAttribute("aria-modal", "true");
  modal.setAttribute("aria-labelledby", "ci-modal-instruction-title");
  modalTitle.id = "ci-modal-instruction-title";
  modal.append(modalHeader, modalBody, modalFooter);
  const backdrop = el("div", "ci-modal-backdrop");
  backdrop.append(modal);
  function closeInstructionModal() {
    backdrop.classList.remove("is-open");
    document.removeEventListener("keydown", onModalEsc);
    titleInp.value = "";
    bodyInp.value = "";
  }
  function openInstructionModal() {
    backdrop.classList.add("is-open");
    document.addEventListener("keydown", onModalEsc);
    void titleInp.focus();
  }
  function onModalEsc(e: KeyboardEvent) {
    if (e.key === "Escape") {
      e.preventDefault();
      closeInstructionModal();
    }
  }
  openModalBtn.addEventListener("click", () => {
    openInstructionModal();
  });
  cancelModal.addEventListener("click", () => {
    closeInstructionModal();
  });
  backdrop.addEventListener("click", (e) => {
    if (e.target === backdrop) {
      closeInstructionModal();
    }
  });
  addInst.addEventListener("click", async () => {
    const title = titleInp.value.trim();
    const instruction = bodyInp.value.trim();
    if (!title || !instruction) {
      alert("Title and content required.");
      return;
    }
    shell.instructionsDoc.global = shell.instructionsDoc.global || [];
    shell.instructionsDoc.global.push({ title, instruction });
    await saveInstructions();
    closeInstructionModal();
    rebuildInstCombo();
  });

  container.append(wrap, backdrop);
}
