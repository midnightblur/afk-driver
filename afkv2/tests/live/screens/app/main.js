import { driverForm } from "./screens/driver.js";
import { planner } from "./screens/planner.js";
import { routeList } from "./screens/routes.js";

const SCREENS = { routes: routeList, planner, driver: driverForm };
let close;

function show() {
  const [, screen = "routes", id] = location.hash.split("/");
  const root = document.getElementById("screen");
  close?.();
  root.replaceChildren();
  close = (SCREENS[screen] ?? routeList)(root, id);
}

addEventListener("hashchange", show);
show();
