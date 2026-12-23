import { readFile } from "node:fs/promises";
import http from "node:http";
import path from "node:path";

const TYPES = { ".html": "text/html", ".js": "text/javascript", ".css": "text/css" };
const port = Number(process.env.PORT || process.argv[2]);

http.createServer(async (request, response) => {
  const name = new URL(request.url, "http://localhost").pathname;
  const file = path.join("dist", path.normalize(name === "/" ? "index.html" : name));
  try {
    const body = await readFile(file);
    response.writeHead(200, { "content-type": TYPES[path.extname(file)] || "text/plain", "cache-control": "no-store" }).end(body);
  } catch {
    response.writeHead(404).end();
  }
}).listen(port, "127.0.0.1");
