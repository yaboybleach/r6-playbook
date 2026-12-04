/**
 * The app's API, in the app itself (docs/plan_in_app.md): the page talks to this server only.
 *
 * Moving off the Python helper one part at a time: a request this server has a route for is
 * answered here; anything else is passed through to the helper (on its own internal port) until
 * that part is ported too. The page never notices which side answered.
 *
 * The same rules as the Python server (r6playbook/app/server.py):
 * - only this PC: the Host header must be localhost or 127.0.0.1 (no DNS rebinding);
 * - every change (POST) carries the token the page gets in its HTML.
 */
import * as fs from "fs";
import * as http from "http";
import { ForbiddenError, UserError } from "../core/errors";


export type Json = Record<string, any> | any[] | null;
export interface Req {
  method: string;
  path: string;
  query: URLSearchParams;
  body: any; // parsed JSON (POST)
  raw: http.IncomingMessage;
}
export type Handler = (req: Req, res: http.ServerResponse) => Promise<Json | void> | Json | void;

const HOSTS = new Set(["localhost", "127.0.0.1"]);
const MAX_BODY = 5_000_000;

export class HttpError extends Error {
  constructor(public status: number, message: string) {
    super(message);
  }
}

export class ApiServer {
  private routes: { method: string; match: (p: string) => boolean; handler: Handler }[] = [];
  private server: http.Server | null = null;

  constructor(
    private token: string,
    private helperBase: () => string | null, // the Python helper, while parts are still there
    private log: (line: string) => void,
  ) {}

  /** A route: an exact path, or a prefix ending in "*". */
  on(method: "GET" | "POST", pattern: string, handler: Handler): this {
    const match = pattern.endsWith("*") ? (p: string) => p.startsWith(pattern.slice(0, -1)) : (p: string) => p === pattern;
    this.routes.push({ method, match, handler });
    return this;
  }

  listen(port: number): Promise<void> {
    this.server = http.createServer((req, res) => void this.handle(req, res));
    return new Promise((resolve, reject) => {
      this.server!.once("error", reject);
      this.server!.listen(port, "127.0.0.1", () => resolve());
    });
  }

  close(): void {
    this.server?.close();
  }

  private async handle(req: http.IncomingMessage, res: http.ServerResponse): Promise<void> {
    try {
      const host = (req.headers.host || "").replace(/:\d+$/, "").replace(/^\[|\]$/g, "");
      if (!HOSTS.has(host)) return send(res, 403, { error: "wrong host" });
      const url = new URL(req.url || "/", "http://localhost");
      const method = req.method || "GET";
      const route = this.routes.find((r) => r.method === method && r.match(url.pathname));
      if (!route) return this.proxy(req, res);
      let body: any = null;
      if (method === "POST") {
        if ((req.headers["x-r6playbook-token"] || "") !== this.token) return send(res, 403, { error: "missing token" });
        const text = await readBody(req);
        try {
          body = text ? JSON.parse(text) : {};
        } catch {
          return send(res, 400, { error: "bad JSON" });
        }
      }
      const out = await route.handler({ method, path: url.pathname, query: url.searchParams, body, raw: req }, res);
      if (!res.headersSent) send(res, 200, out ?? {});
    } catch (e: any) {
      if (res.headersSent) return void res.end();
      if (e instanceof HttpError) return send(res, e.status, { error: e.message });
      if (e instanceof UserError || e instanceof ForbiddenError) return send(res, e.status, { error: e.message });
      this.log(`api: ${req.method} ${req.url}: ${e?.stack || e}`);
      send(res, 500, { error: String(e?.message || e) });
    }
  }

  /** Not ported yet: to the Python helper, streamed both ways (videos with byte ranges too). */
  private proxy(req: http.IncomingMessage, res: http.ServerResponse): void {
    const base = this.helperBase();
    if (!base) return send(res, 404, { error: "not found" });
    const target = new URL(req.url || "/", base);
    const headers = { ...req.headers, host: target.host };
    const up = http.request(target, { method: req.method, headers }, (r) => {
      res.writeHead(r.statusCode || 502, r.headers);
      r.pipe(res);
    });
    up.on("error", (e) => {
      if (!res.headersSent) send(res, 502, { error: `the helper didn't answer: ${e.message}` });
      else res.end();
    });
    req.pipe(up);
    res.on("close", () => up.destroy());
  }
}

export function send(res: http.ServerResponse, status: number, body: Json | Buffer | string, type = "application/json"): void {
  const data = Buffer.isBuffer(body) ? body : Buffer.from(typeof body === "string" ? body : JSON.stringify(body));
  res.writeHead(status, { "Content-Type": type, "Content-Length": data.length, "Cache-Control": "no-store" });
  res.end(data);
}

/** A file, with byte ranges (the video player seeks with them). */
export function sendFile(req: http.IncomingMessage, res: http.ServerResponse, file: string, type: string): void {
  const size = fs.statSync(file).size;
  let start = 0, end = size - 1;
  const m = /^bytes=(\d*)-(\d*)$/.exec(String(req.headers.range || ""));
  if (m) {
    if (m[1]) start = Number(m[1]);
    if (m[2]) end = Math.min(size - 1, Number(m[2]));
    if (!m[1] && m[2]) (start = Math.max(0, size - Number(m[2]))), (end = size - 1);
    if (start > end || start >= size) {
      res.writeHead(416, { "Content-Range": `bytes */${size}` });
      return void res.end();
    }
    res.writeHead(206, { "Content-Type": type, "Content-Length": end - start + 1, "Content-Range": `bytes ${start}-${end}/${size}`, "Accept-Ranges": "bytes" });
  } else {
    res.writeHead(200, { "Content-Type": type, "Content-Length": size, "Accept-Ranges": "bytes" });
  }
  fs.createReadStream(file, { start, end }).pipe(res);
}

function readBody(req: http.IncomingMessage): Promise<string> {
  return new Promise((resolve, reject) => {
    const chunks: Buffer[] = [];
    let n = 0;
    req.on("data", (c: Buffer) => {
      n += c.length;
      if (n > MAX_BODY) {
        reject(new HttpError(413, "too big"));
        req.destroy();
      } else chunks.push(c);
    });
    req.on("end", () => resolve(Buffer.concat(chunks).toString("utf8")));
    req.on("error", reject);
  });
}

