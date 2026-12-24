/**
 * The planner screen, and the form of a driver that uses the same fields, in headless Chrome.
 *   moves.mjs moves <address> <folder>   makes each move of a user, prints 1 JSON object that says which ones worked,
 *                                        and leaves a picture of the screen after each move: <folder>/<move>.png
 *   moves.mjs alike <folder> <folder>    compares the pictures of 2 sides, prints 1 JSON object that says how much of
 *                                        the screen looks the same after each move, in percent
 *   moves.mjs picture <address> <file>   takes 1 picture of the whole page
 *   moves.mjs walk <address> <folder>    opens each hash route that a link or a table row leads to, prints 1 JSON list with
 *                                        what each route shows, and leaves <folder>/<number>.png of each
 * It writes the profile of the browser to a new folder in the current folder. The caller deletes it: a stopped Chrome
 * can hold its files for half a minute.
 */

import { spawn } from "node:child_process";
import { mkdtemp, readFile, writeFile } from "node:fs/promises";
import path from "node:path";

import { Cdp, findChrome, until } from "../run_page_tip_browser.mjs";

// Both are only limits, long enough for a busy machine: each wait ends as soon as the page is there.
const START_MS = 60_000;  // for the browser, and for a page
const CHANGE_MS = 3000;  // for the effect of 1 move; a move that does not work costs the whole time
const MOST_STOPS = 20;

const PAGE = `(() => {
  document.documentElement.style.caretColor = "transparent";  // a caret blinks: 2 pictures of 1 screen would differ
  const boxOf = node => { const { x, y, width, height } = node.getBoundingClientRect(); return { x, y, width, height }; };
  const byText = (selector, words) => [...document.querySelectorAll(selector)].find(node => words.test(node.textContent.trim()));
  const input = () => document.getElementById(byText("label", /^Name/).htmlFor);
  window.probe = {
    stop: name => { const node = document.querySelector('.canvas [aria-label="Stop ' + name + '"]'); return node && boxOf(node); },
    stops: () => document.querySelectorAll('.canvas [aria-label^="Stop "]').length,
    apart: () => {
      const places = [...document.querySelectorAll('.canvas [aria-label^="Stop "]')].map(node => JSON.stringify(boxOf(node)));
      return new Set(places).size === places.length;
    },
    lines: () => document.querySelectorAll(".canvas line").length,
    dialog: () => document.querySelector("[role=dialog], [role=alertdialog], dialog[open]")?.textContent ?? "",
    at: (selector, words) => { const node = byText(selector, new RegExp(words, "i")); return node && boxOf(node); },
    star: () => /\\*/.test(byText("label", /^Name/).textContent),
    selectName: () => { input().focus(); input().select(); },
    unsaved: () => /unsaved/i.test(document.querySelector("main").innerText),
    formText: () => document.querySelector("form").innerText,
    carriers: () => document.querySelector(".multi-pick button")?.textContent ?? "",
    portSeen: name => {
      const box = document.querySelector('.canvas [aria-label="Stop ' + name + '"]');
      const edge = box.getBoundingClientRect().right;
      const painted = style => style.visibility !== "hidden" && Number(style.opacity) > 0.2 &&
        (style.backgroundColor !== "rgba(0, 0, 0, 0)" || style.backgroundImage !== "none" || parseFloat(style.borderTopWidth) > 0);
      return [...box.querySelectorAll("*")].some(node => {
        const area = node.getBoundingClientRect();
        return area.right > edge - 12 && area.width >= 5 && area.height >= 5 &&
          [null, "::before", "::after"].some(part => painted(getComputedStyle(node, part)) && (!part || getComputedStyle(node, part).content !== "none"));
      });
    },
  };
})()`;

/** The hands and the eyes of a user on the page of 1 tab. */
function userOf(page) {
  const js = async expression => {
    const { result, exceptionDetails } = await page.call("Runtime.evaluate", { expression, returnByValue: true, awaitPromise: true });
    if (exceptionDetails) throw new Error(`${expression}: ${exceptionDetails.exception?.description ?? exceptionDetails.text}`);
    return result.value;
  };
  /** The value of `expression`, read until it is true or the time of 1 change is over. */
  const soon = async expression => {
    for (const stop = Date.now() + CHANGE_MS; ;) {
      const value = await js(expression);
      if (value || Date.now() > stop) return value;
      await new Promise(done => setTimeout(done, 40));
    }
  };
  const mouse = (type, { x, y }, buttons) => page.call("Input.dispatchMouseEvent", { type, x, y, button: "left", buttons, clickCount: 1 });
  const press = async place => {
    await mouse("mouseMoved", place, 0);
    await mouse("mousePressed", place, 1);
    await mouse("mouseReleased", place, 0);
  };
  const drag = async (from, to) => {
    await mouse("mouseMoved", from, 0);
    await mouse("mousePressed", from, 1);
    for (let step = 1; step <= 6; step += 1) {
      await mouse("mouseMoved", { x: from.x + (to.x - from.x) * step / 6, y: from.y + (to.y - from.y) * step / 6 }, 1);
    }
    await mouse("mouseReleased", to, 0);
  };
  const key = async name => {
    const code = { Delete: 46, Backspace: 8, Tab: 9 }[name];
    for (const type of ["keyDown", "keyUp"]) await page.call("Input.dispatchKeyEvent", { type, key: name, code: name, windowsVirtualKeyCode: code });
  };
  const pressText = async (selector, words) => {
    const box = await soon(`probe.at(${JSON.stringify(selector)}, ${JSON.stringify(words)})`);
    if (box) await press({ x: box.x + box.width / 2, y: box.y + box.height / 2 });
    return Boolean(box);
  };
  const rename = async () => {
    await js("probe.selectName()");
    await page.call("Input.insertText", { text: "Evening round" });
  };
  /** Press + Stop until it adds no stop; the count is the limit of the route. */
  const fill = async () => {
    for (let count = await js("probe.stops()"); count < MOST_STOPS; count += 1) {
      await pressText("button", "^\\+ Stop$");
      if (!await soon(`probe.stops() > ${count}`)) return count;
    }
    return MOST_STOPS;
  };
  const grip = async name => { const box = await js(`probe.stop("${name}")`); return { x: box.x + 20, y: box.y + box.height / 2 }; };
  return { js, soon, press, drag, key, pressText, rename, fill, grip };
}

const MOVES = {
  async drag({ drag, grip, soon }) {
    const from = await grip("Depot");
    await drag(from, { x: from.x + 40, y: from.y + 140 });
    return soon(`probe.stop("Depot").y > ${from.y + 40}`);
  },
  async delete({ grip, key, press, pressText, soon }) {
    await press(await grip("Harbour"));
    await key("Delete");
    if (!await soon("probe.dialog()") || !await pressText("button", "^(delete|yes|ok)")) return false;
    return soon("probe.stops() === 2");
  },
  async required({ js, key, soon }) {
    const star = await js("probe.star()");
    await js("probe.selectName()");
    await key("Backspace");
    await key("Tab");
    return star && soon("/required/i.test(probe.formText())");
  },
  async carriers({ pressText, soon }) {
    if (!await pressText(".multi-pick button", "North")) return false;
    await pressText(".multi-pick .options label", "Blue Line");
    await pressText(".multi-pick .options label", "City Bikes");
    return soon("/North Freight.*Blue Line.*City Bikes/.test(probe.carriers())");
  },
  async leave({ js, pressText, rename, soon }) {
    await rename();
    for (const link of ["^Routes$", "^Parcel routes$"]) {
      await pressText("a", link);
      if (!/sav|leav|los/i.test(await soon("probe.dialog()"))) return false;
      await pressText("[role=dialog] button, [role=alertdialog] button, dialog[open] button", "^(stay|cancel|no|keep)");
      if (!await soon("!probe.dialog()")) return false;
    }
    return js("location.hash === '#/planner/1'");
  },
  async unsaved({ js, rename, soon }) {
    const before = await js("probe.unsaved()");
    await rename();
    return !before && soon("probe.unsaved()");
  },
  handle: ({ js }) => js('probe.portSeen("Harbour")'),
  async line({ drag, grip, js, soon }) {
    const box = await js('probe.stop("Depot")');
    await drag({ x: box.x + box.width - 1, y: box.y + box.height / 2 }, await grip("Market"));
    return soon("probe.lines() === 2");
  },
  async apart({ fill, js }) {
    await fill();
    return js("probe.apart()");
  },
  limit: ({ fill }) => fill(),
  async driver({ pressText, soon }) {
    await pressText("a", "^Routes$");
    await pressText("a", "^Mia Berg$");
    return soon("/Zones/.test(document.querySelector('main').innerText)");
  },
};

async function moves(inTab, address, folder) {
  const seen = {};
  for (const [name, move] of Object.entries(MOVES)) {
    seen[name] = await inTab(`${address}#/planner/1`, async page => {
      const user = userOf(page);
      await until("the planner screen", () => user.js(`document.querySelectorAll('.canvas [aria-label^="Stop "]').length === 3`), Boolean, START_MS);
      await user.js(PAGE);
      const works = await move(user);
      await shoot(page, path.join(folder, `${name}.png`));
      return works;
    });
  }
  console.log(JSON.stringify(seen));
}

/** How much of 2 pictures looks the same, in percent of the tiles that show something: a tile of 1 plain colour on both sides does not count. */
const ALIKE = `async pictures => {
  const TILE = 8, SEEN = 16;  // the side of a tile in px, and the least difference of a colour that counts, of 255
  const images = await Promise.all(pictures.map(async data => {
    const image = new Image();
    image.src = "data:image/png;base64," + data;
    await image.decode();
    return image;
  }));
  const width = Math.max(...images.map(image => image.width)), height = Math.max(...images.map(image => image.height));
  const [one, other] = images.map(image => {
    const paper = new OffscreenCanvas(width, height).getContext("2d");
    paper.drawImage(image, 0, 0);
    return paper.getImageData(0, 0, width, height).data;
  });
  let drawn = 0, same = 0;
  for (let top = 0; top < height; top += TILE) {
    for (let left = 0; left < width; left += TILE) {
      const first = (top * width + left) * 4;
      let plain = true, equal = true;
      for (let y = top; y < Math.min(top + TILE, height); y += 1) {
        for (let x = left; x < Math.min(left + TILE, width); x += 1) {
          for (let part = 0; part < 3; part += 1) {
            const at = (y * width + x) * 4 + part;
            plain &&= one[at] === one[first + part] && other[at] === other[first + part];
            equal &&= Math.abs(one[at] - other[at]) < SEEN;
          }
        }
      }
      if (plain && equal) continue;
      drawn += 1;
      if (equal) same += 1;
    }
  }
  return Math.floor(1000 * same / drawn) / 10;
}`;

async function alike(inTab, ...folders) {
  const shares = {};
  for (const name of Object.keys(MOVES)) {
    const pictures = await Promise.all(folders.map(folder => readFile(path.join(folder, `${name}.png`), "base64")));
    shares[name] = await inTab("about:blank", page => userOf(page).js(`(${ALIKE})(${JSON.stringify(pictures)})`));
  }
  console.log(JSON.stringify(shares));
}

function picture(inTab, address, file) {
  return inTab(address, async page => {
    const drawn = "document.readyState === 'complete' && [...document.images].every(image => image.complete) && document.body.innerText.trim() !== ''";
    await until("the page", async () => (await page.call("Runtime.evaluate", { expression: drawn })).result.value, Boolean, START_MS);
    await shoot(page, file);
  });
}

const MOST_ROUTES = 60;
const LOOK = `(() => {
  const partsOf = root => {
    const parts = [], walker = document.createTreeWalker(root, NodeFilter.SHOW_TEXT);
    while (walker.nextNode()) if (!walker.currentNode.parentElement.closest("script, style, template")) parts.push(walker.currentNode.data);
    for (const node of root.querySelectorAll("[placeholder], [aria-label], [title]")) parts.push(node.placeholder ?? "", node.ariaLabel ?? "", node.title ?? "");
    return parts.map(part => part.replace(/\\s+/g, " ").trim()).filter(Boolean);
  };
  const links = root => [...root.querySelectorAll('a[href*="#/"]')].map(node => node.getAttribute("href")).filter(link => link.startsWith("#/"));
  return { route: location.hash, parts: partsOf(document.body), links: links(document),
    notes: [...document.querySelectorAll(".mockup-note, [data-mockup-note-key]")].map(note => ({ links: links(note) })),
    rows: document.querySelectorAll("tbody tr").length };
})()`;

// The controls of the reviewer bar, such as a switch of the user: the bar is the outermost fixed or sticky box around the key of the notes.
const CONTROLS = `(() => {
  let bar = document.querySelector("[data-mockup-note-key]");
  for (let node = bar; node && node !== document.body; node = node.parentElement) if (/fixed|sticky/.test(getComputedStyle(node).position)) bar = node;
  return bar ? [...bar.querySelectorAll("button, option, input[type=radio], input[type=checkbox]")] : [];
})()`;
const USE = `node => {
  if (node.tagName !== "OPTION") return node.click();
  node.selected = true;
  node.parentElement.dispatchEvent(new Event("change", { bubbles: true }));
}`;

/**
 * Each route that a user reaches from the first screen by a link or a click on 1 of the first rows of a table. At the end it
 * uses each control of the reviewer bar, and opens the routes that only then have a link.
 */
function walk(inTab, address, folder) {
  return inTab(address, async page => {
    const js = async expression => (await page.call("Runtime.evaluate", { expression, returnByValue: true })).result.value;
    const rest = () => new Promise(resolve => setTimeout(resolve, 150));
    const go = async route => { await js(`location.hash = ${JSON.stringify(route)}`); await rest(); };
    await until("the page", () => js("document.readyState === 'complete' && document.body.innerText.trim() !== ''"), Boolean, START_MS);
    await rest();
    const seen = [], waiting = [(await js("location.hash")) || ""];
    const visit = async () => {
      while (waiting.length && seen.length < MOST_ROUTES) {
        const route = waiting.shift();
        if (seen.some(one => one.asked === route)) continue;
        if (route) await go(route);
        const look = { asked: route, ...await js(LOOK) };
        await shoot(page, path.join(folder, `${seen.length}.png`));
        seen.push(look);
        waiting.push(...look.links);
        for (let row = 0; row < Math.min(look.rows, 3); row += 1) {
          await js(`document.querySelectorAll("tbody tr")[${row}]?.click()`);
          await rest();
          const now = await js("location.hash");
          if (now !== look.route) { waiting.push(now); await go(look.route || "#/"); }
        }
      }
    };
    await visit();
    const controls = await js(`${CONTROLS}.length`);
    for (let control = 0; control < controls; control += 1) {
      await js(`(${USE})(${CONTROLS}[${control}] ?? document.body)`);
      await rest();
      waiting.push(...(await js(LOOK)).links);
      await visit();
    }
    console.log(JSON.stringify(seen));
  });
}

async function shoot(page, file) {
  const { cssContentSize } = await page.call("Page.getLayoutMetrics");
  const format = file.endsWith(".png") ? { format: "png" } : { format: "jpeg", quality: 80 };
  const { data } = await page.call("Page.captureScreenshot", { ...format, captureBeyondViewport: true, clip: { ...cssContentSize, scale: 1 } });
  await writeFile(file, Buffer.from(data, "base64"));
}

async function main(verb, ...args) {
  const profile = await mkdtemp(path.resolve("chrome-"));
  const diagnostics = [];
  let chrome, browser;
  try {
    chrome = spawn(await findChrome(), ["--headless=new", "--remote-debugging-port=0", `--user-data-dir=${profile}`, "--no-first-run",
      "--no-default-browser-check", "--disable-background-networking", "--disable-component-update", "--disable-sync", "--window-size=1200,800",
      "about:blank"], { windowsHide: true, stdio: "ignore" });
    const active = path.join(profile, "DevToolsActivePort");
    const [port, route] = await until("Chrome", async () => (await readFile(active, "utf8")).trim().split(/\r?\n/), value => value.length >= 2, START_MS);
    browser = new Cdp(`ws://127.0.0.1:${port}${route}`, diagnostics, START_MS);
    await browser.open();
    /** What `use` returns for a new tab at `address`. Each move gets its own: a page that asks before it closes can stop a `Page.navigate`, and never stops a new tab. */
    const inTab = async (address, use) => {
      const { targetId } = await browser.call("Target.createTarget", { url: address });
      const page = new Cdp(`ws://127.0.0.1:${port}/devtools/page/${targetId}`, diagnostics, START_MS);
      try {
        await page.open();
        return await use(page);
      } finally {
        page.close();
        await browser.call("Target.closeTarget", { targetId });
      }
    };
    await { moves, alike, picture, walk }[verb](inTab, ...args);
  } finally {
    browser?.close();
    chrome?.kill();
    chrome?.unref();
  }
}

main(...process.argv.slice(2)).catch(error => {
  console.error(error.stack);
  process.exitCode = 1;
});
