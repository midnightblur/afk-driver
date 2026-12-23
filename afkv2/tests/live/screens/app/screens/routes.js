import { element } from "../components/dom.js";
import { drivers, routes } from "../data.js";

export function routeList(root) {
  root.append(element("h1", "", "Routes"));
  for (const [items, screen] of [[routes, "planner"], [drivers, "driver"]]) {
    for (const item of items) {
      const link = element("a", "", item.name);
      link.href = `#/${screen}/${item.id}`;
      const row = element("p");
      row.append(link);
      root.append(row);
    }
  }
}
