export function element(tag, className = "", text = "") {
  const made = document.createElement(tag);
  if (className) made.className = className;
  if (text) made.textContent = text;
  return made;
}

/** Asks a question in a dialog, and resolves to true when the user picks `yes`. */
export function ask(question, yes, no) {
  return new Promise(resolve => {
    const dialog = element("div", "dialog");
    dialog.setAttribute("role", "dialog");
    dialog.setAttribute("aria-label", question);
    const panel = element("div");
    const buttons = element("div", "bar");
    for (const [text, answer] of [[no, false], [yes, true]]) {
      const button = element("button", answer ? "main" : "", text);
      button.addEventListener("click", () => { dialog.remove(); resolve(answer); });
      buttons.append(button);
    }
    panel.append(element("p", "", question), buttons);
    dialog.append(panel);
    document.body.append(dialog);
  });
}
