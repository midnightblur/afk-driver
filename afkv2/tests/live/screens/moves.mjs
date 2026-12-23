/** Make the moves of the planner screen in headless Chrome: `moves.mjs <address> [<screenshot file>]` prints 1 JSON object that says which moves worked. */

import { spawn } from "node:child_process";
import { mkdtemp, readFile, rm, writeFile } from "node:fs/promises";
import os from "node:os";
import path from "node:path";

import { Cdp, findChrome, getJson, terminateProcess, until } from "../run_page_tip_browser.mjs";

const PAGE = `(() => {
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
    clearName: () => { input().focus(); input().select(); },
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

async function moves(page, address, shot) {
  const js = async expression => {
    const { result, exceptionDetails } = await page.call("Runtime.evaluate", { expression, returnByValue: true, awaitPromise: true });
    if (exceptionDetails) throw new Error(`${expression}: ${exceptionDetails.exception?.description ?? exceptionDetails.text}`);
    return result.value;
  };
  const settle = () => js("new Promise(done => setTimeout(done, 80))");
  const mouse = (type, { x, y }, buttons) => page.call("Input.dispatchMouseEvent", { type, x, y, button: "left", buttons, clickCount: 1 });
  const middle = box => ({ x: box.x + box.width / 2, y: box.y + box.height / 2 });
  const press = async place => {
    await mouse("mouseMoved", place, 0);
    await mouse("mousePressed", place, 1);
    await mouse("mouseReleased", place, 0);
    await settle();
  };
  const drag = async (from, to) => {
    await mouse("mouseMoved", from, 0);
    await mouse("mousePressed", from, 1);
    for (let step = 1; step <= 6; step += 1) {
      await mouse("mouseMoved", { x: from.x + (to.x - from.x) * step / 6, y: from.y + (to.y - from.y) * step / 6 }, 1);
    }
    await mouse("mouseReleased", to, 0);
    await settle();
  };
  const key = async name => {
    const code = { Delete: 46, Backspace: 8, Tab: 9 }[name];
    for (const type of ["keyDown", "keyUp"]) await page.call("Input.dispatchKeyEvent", { type, key: name, code: name, windowsVirtualKeyCode: code });
    await settle();
  };
  const pressText = async (selector, words) => {
    const box = await js(`probe.at(${JSON.stringify(selector)}, ${JSON.stringify(words)})`);
    if (box) await press(middle(box));
    return Boolean(box);
  };
  const open = async () => {
    await page.call("Page.navigate", { url: "about:blank" });
    await page.call("Page.navigate", { url: `${address}#/planner/1` });
    await until("the planner screen", () => js(`location.href.startsWith(${JSON.stringify(address)}) && document.querySelectorAll('.canvas [aria-label^="Stop "]').length === 3`), Boolean);
    await js(PAGE);
  };
  const fill = async () => { for (let count = 0; count < 12; count += 1) await pressText("button", "^\\+ Stop$"); };
  const grip = async name => { const box = await js(`probe.stop("${name}")`); return { x: box.x + 20, y: box.y + box.height / 2 }; };
  const checks = {
    async drag() {
      const from = await grip("Depot");
      await drag(from, { x: from.x + 40, y: from.y + 140 });
      return (await grip("Depot")).y - from.y > 60;
    },
    async delete() {
      await press(await grip("Harbour"));
      await key("Delete");
      if (!await js("probe.dialog()") || !await pressText("button", "^(delete|yes|ok)")) return false;
      return await js("probe.stops()") === 2;
    },
    async required() {
      const star = await js("probe.star()");
      await js("probe.clearName()");
      await key("Backspace");
      await key("Tab");
      return star && /required/i.test(await js("probe.formText()"));
    },
    async carriers() {
      if (!await pressText(".multi-pick button", "North")) return false;
      await pressText(".multi-pick .options label", "Blue Line");
      await pressText(".multi-pick .options label", "City Bikes");
      return /North Freight.*Blue Line.*City Bikes/.test(await js("probe.carriers()"));
    },
    async leave() {
      await js("probe.clearName()");
      await page.call("Input.insertText", { text: "Evening round" });
      for (const link of ["^Routes$", "^Parcel routes$"]) {
        await pressText("a", link);
        if (!/sav|leav|los/i.test(await js("probe.dialog()"))) return false;
        await pressText("[role=dialog] button, [role=alertdialog] button, dialog[open] button", "^(stay|cancel|no|keep)");
      }
      return await js("location.hash") === "#/planner/1";
    },
    async unsaved() {
      const marked = () => js("/unsaved/i.test(document.querySelector('main').innerText)");
      const before = await marked();
      await js("probe.clearName()");
      await page.call("Input.insertText", { text: "Evening round" });
      await settle();
      return !before && await marked();
    },
    async handle() {
      return js('probe.portSeen("Harbour")');
    },
    async line() {
      const box = await js('probe.stop("Depot")');
      await drag({ x: box.x + box.width - 1, y: box.y + box.height / 2 }, await grip("Market"));
      return await js("probe.lines()") === 2;
    },
    async apart() {
      await fill();
      return js("probe.apart()");
    },
    async limit() {
      await fill();
      return js("probe.stops()");
    },
  };
  const seen = {};
  for (const [name, check] of Object.entries(checks)) {
    await open();
    seen[name] = await check();
  }
  if (shot) {
    await open();
    const { data } = await page.call("Page.captureScreenshot", { format: "jpeg", quality: 70 });
    await writeFile(shot, Buffer.from(data, "base64"));
  }
  return seen;
}

async function main(address, shot) {
  const profile = await mkdtemp(path.join(os.tmpdir(), "afkv2-moves-"));
  const diagnostics = [];
  let chrome, browser, page;
  try {
    chrome = spawn(await findChrome(), ["--headless=new", "--remote-debugging-port=0", `--user-data-dir=${profile}`, "--no-first-run",
      "--no-default-browser-check", "--disable-background-networking", "--disable-component-update", "--disable-sync", "--window-size=1200,800",
      "about:blank"], { windowsHide: true, stdio: "ignore" });
    const active = path.join(profile, "DevToolsActivePort");
    const [port, route] = await until("Chrome", async () => (await readFile(active, "utf8")).trim().split(/\r?\n/), value => value.length >= 2);
    browser = new Cdp(`ws://127.0.0.1:${port}${route}`, diagnostics);
    await browser.open();
    const targets = await until("a tab", () => getJson(Number(port), "/json/list"), list => list.some(item => item.type === "page"));
    page = new Cdp(targets.find(item => item.type === "page").webSocketDebuggerUrl, diagnostics);
    await page.open();
    console.log(JSON.stringify(await moves(page, address, shot)));
  } finally {
    page?.close();
    await browser?.call("Browser.close").catch(() => {});
    browser?.close();
    chrome?.unref();
    await terminateProcess(chrome, 5000).catch(error => console.error(error.message));  // a slow exit does not void the answer
    await rm(profile, { recursive: true, force: true, maxRetries: 5, retryDelay: 200 }).catch(error => console.error(error.message));
  }
}

main(process.argv[2], process.argv[3]).catch(error => {
  console.error(error.stack);
  process.exitCode = 1;
});
