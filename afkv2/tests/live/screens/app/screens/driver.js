import { element } from "../components/dom.js";
import { multiPick, textField } from "../components/fields.js";
import { drivers, zones } from "../data.js";

export function driverForm(root, id) {
  const driver = drivers.find(item => item.id === id);
  const next = structuredClone(driver);
  const name = textField({ id: "driver-name", label: "Name", value: next.name, required: true, onInput: value => { next.name = value; } });
  const areas = multiPick({ label: "Zones", options: zones, values: next.zones, onChange: values => { next.zones = values; } });
  const save = element("button", "main", "Save");
  save.addEventListener("click", () => { if (name.check()) Object.assign(driver, next); });
  root.append(element("h1", "", "Driver"), name, areas, save);
}
