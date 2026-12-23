// mockup
import { ask, element } from "../components/dom.js";
import { multiPick, textField } from "../components/fields.js";
// build
//| import { element } from "../components/dom.js";
// end
import { carriers, routes } from "../data.js";

const STOP_WIDTH = 120, STOP_HEIGHT = 44;
// mockup
const WIDTH = 640, HEIGHT = 380;
const MAX_STOPS = 5;
// build
//| const MAX_STOPS = 8;
// end

/** The planner of 1 route: its stops and lines on a canvas, and its form. Answers the function that closes the screen. */
export function planner(root, id) {
  const saved = routes.find(item => item.id === id);
  const route = structuredClone(saved);
  const screen = new AbortController();
  let selected = null;
  let changed = false;

  const canvas = element("div", "canvas");
  canvas.setAttribute("role", "application");
  canvas.setAttribute("aria-label", "Route canvas");
  const message = element("p", "message");
  message.setAttribute("role", "status");
  const save = element("button", "main", "Save");
  save.disabled = true;

  // mockup
  const unsaved = element("span", "", "Unsaved changes");
  unsaved.hidden = true;
  // end

  function touch() {
    changed = true;
    save.disabled = false;
    // mockup
    unsaved.hidden = false;
    // end
    message.textContent = "";
  }

  function lines() {
    const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
    for (const { from, to } of route.lines) {
      const [start, end] = [from, to].map(key => route.stops.find(stop => stop.id === key));
      const line = document.createElementNS(svg.namespaceURI, "line");
      const ends = { x1: start.x + STOP_WIDTH, y1: start.y + STOP_HEIGHT / 2, x2: end.x, y2: end.y + STOP_HEIGHT / 2 };
      for (const [key, value] of Object.entries(ends)) line.setAttribute(key, value);
      svg.append(line);
    }
    return svg;
  }

  function draw() {
    canvas.replaceChildren(lines(), ...route.stops.map(boxOf));
  }

  function select(stop) {
    selected = stop.id;
    for (const box of canvas.querySelectorAll(".stop")) box.classList.toggle("selected", box.dataset.stop === selected);
  }

  function boxOf(stop) {
    const box = element("div", stop.id === selected ? "stop selected" : "stop", stop.name);
    Object.assign(box.style, { left: `${stop.x}px`, top: `${stop.y}px` });
    box.dataset.stop = stop.id;
    box.tabIndex = 0;
    box.setAttribute("role", "button");
    box.setAttribute("aria-label", `Stop ${stop.name}`);
    const port = element("span", "port");
    // mockup
    port.title = "Drag to another stop to draw a line";
    // end
    port.addEventListener("pointerdown", event => startLine(event, stop));
    box.append(port);
    box.addEventListener("pointerdown", event => {
      select(stop);
      // mockup
      startMove(event, stop, box);
      // end
    });
    return box;
  }

  function startLine(event, stop) {
    event.stopPropagation();
    addEventListener("pointerup", end => {
      const to = document.elementFromPoint(end.clientX, end.clientY)?.closest("[data-stop]")?.dataset.stop;
      if (!to || to === stop.id || route.lines.some(line => line.from === stop.id && line.to === to)) return;
      route.lines.push({ from: stop.id, to });
      touch();
      draw();
    }, { once: true, signal: screen.signal });
  }

  // mockup
  function startMove(event, stop, box) {
    const grip = { x: event.clientX - stop.x, y: event.clientY - stop.y };
    const drop = new AbortController();
    const within = (value, limit) => Math.min(Math.max(value, 0), limit);
    addEventListener("pointermove", next => {
      stop.x = within(next.clientX - grip.x, WIDTH - STOP_WIDTH);
      stop.y = within(next.clientY - grip.y, HEIGHT - STOP_HEIGHT);
      Object.assign(box.style, { left: `${stop.x}px`, top: `${stop.y}px` });
      canvas.querySelector("svg").replaceWith(lines());
      touch();
    }, { signal: drop.signal });
    addEventListener("pointerup", () => drop.abort(), { once: true });
  }

  document.addEventListener("keydown", async event => {
    const stop = route.stops.find(item => item.id === selected);
    if (event.key !== "Delete" || !stop || event.target.matches("input")) return;
    if (!await ask(`Delete the stop ${stop.name} and its lines?`, "Delete", "Cancel")) return;
    route.stops = route.stops.filter(item => item !== stop);
    route.lines = route.lines.filter(line => line.from !== stop.id && line.to !== stop.id);
    selected = null;
    touch();
    draw();
  }, { signal: screen.signal });

  document.addEventListener("click", async event => {
    const link = event.target.closest("a[href^='#']");
    if (!link || !changed) return;
    event.preventDefault();
    if (!await ask("Leave without saving? Your changes are lost.", "Leave", "Stay")) return;
    changed = false;
    location.hash = link.getAttribute("href");
  }, { capture: true, signal: screen.signal });
  // end

  const add = element("button", "", "+ Stop");
  add.addEventListener("click", () => {
    if (route.stops.length >= MAX_STOPS) {
      message.textContent = `A route holds at most ${MAX_STOPS} stops`;
      return;
    }
    const number = Math.max(0, ...route.stops.map(stop => Number(stop.id.slice(1)))) + 1;
    route.stops.push({ id: `s${number}`, name: `New ${number}`, x: 30 + (number % 4) * 140, y: 260 + (number % 2) * 60 });
    touch();
    draw();
  });

  // mockup
  const name = textField({ id: "route-name", label: "Name", value: route.name, required: true, compact: true, onInput: value => { route.name = value; touch(); } });
  const pick = multiPick({ label: "Carriers", compact: true, options: carriers, values: route.carriers, onChange: values => { route.carriers = values; touch(); } });
  // build
  //| const name = element("div", "field");
  //| const input = element("input");
  //| Object.assign(input, { id: "route-name", value: route.name });
  //| input.addEventListener("input", () => { route.name = input.value; touch(); });
  //| const caption = element("label", "", "Name");
  //| caption.htmlFor = input.id;
  //| name.append(caption, input);
  //| const pick = element("div", "field");
  //| const list = element("select");
  //| list.id = "route-carriers";
  //| list.append(...carriers.map(item => new Option(item, item, false, route.carriers.includes(item))));
  //| list.addEventListener("change", () => { route.carriers = [list.value]; touch(); });
  //| const title = element("label", "", "Carriers");
  //| title.htmlFor = list.id;
  //| pick.append(title, list);
  // end

  save.addEventListener("click", () => {
    // mockup
    if (!name.check()) return;
    // build
    //| if (!route.name.trim()) return;
    // end
    Object.assign(saved, structuredClone(route));
    changed = false;
    save.disabled = true;
    // mockup
    unsaved.hidden = true;
    // end
    message.textContent = "Saved";
  });

  const bar = element("div", "bar");
  const back = element("a", "", "Routes");
  back.href = "#/routes";
  // mockup
  bar.append(back, element("h1", "", "Route planner"), add, unsaved, save);
  // build
  //| bar.append(back, element("h1", "", "Route planner"), add, save);
  // end
  const form = element("form");
  form.addEventListener("submit", event => event.preventDefault());
  form.append(element("h2", "", "Details"), name, pick);
  const body = element("div", "planner");
  body.append(canvas, form);
  root.append(bar, message, body);
  draw();
  return () => screen.abort();
}
