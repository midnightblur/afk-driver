import { element } from "./dom.js";

/** A text field. `required` draws the star, and shows the error when the user leaves the field empty. */
export function textField({ id, label, value = "", required = false, onInput }) {
  const field = element("div", "field");
  const caption = element("label", "", required ? `${label} *` : label);
  caption.htmlFor = id;
  const input = element("input");
  Object.assign(input, { id, value, required });
  const error = element("div", "error");
  error.setAttribute("role", "alert");
  field.check = () => {
    const wrong = required && !input.value.trim();
    error.textContent = wrong ? `${label} is required` : "";
    field.classList.toggle("wrong", wrong);
    return !wrong;
  };
  input.addEventListener("input", () => { onInput(input.value); if (error.textContent) field.check(); });
  input.addEventListener("blur", field.check);
  field.append(caption, input, error);
  return field;
}

/** A field that takes several values: its button opens the options, with a search and 1 checkbox each. */
export function multiPick({ label, options, values = [], onChange }) {
  const field = element("div", "field multi-pick");
  const open = element("button");
  open.type = "button";
  const list = element("div", "options");
  list.hidden = true;
  const search = element("input");
  search.setAttribute("aria-label", `Search ${label}`);
  search.placeholder = "Search";
  let picked = [...values];
  const show = () => {
    open.textContent = picked.join(", ") || "Select";
    open.setAttribute("aria-label", `${label}: ${picked.join(", ") || "none"}`);
  };
  const rows = options.map(option => {
    const row = element("label");
    const box = element("input");
    Object.assign(box, { type: "checkbox", checked: picked.includes(option) });
    box.addEventListener("change", () => {
      picked = options.filter(item => (item === option ? box.checked : picked.includes(item)));
      show();
      onChange(picked);
    });
    row.append(box, ` ${option}`);
    return row;
  });
  search.addEventListener("input", () => rows.forEach((row, at) => {
    row.hidden = !options[at].toLowerCase().includes(search.value.toLowerCase());
  }));
  open.addEventListener("click", () => { list.hidden = !list.hidden; });
  list.append(search, ...rows);
  show();
  field.append(element("span", "caption", label), open, list);
  return field;
}
