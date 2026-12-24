import assert from "node:assert/strict";
import { test } from "node:test";

import { carriers, routes } from "../app/data.js";

test("each line of a route joins 2 of its stops", () => {
  for (const { stops, lines } of routes) {
    const ids = stops.map(stop => stop.id);
    for (const { from, to } of lines) assert.ok(ids.includes(from) && ids.includes(to));
  }
});

test("each carrier of a route is a known carrier", () => {
  for (const route of routes) assert.deepEqual(route.carriers.filter(name => !carriers.includes(name)), []);
});
