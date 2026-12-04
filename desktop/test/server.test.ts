import * as fs from "fs";
import * as http from "http";
import * as os from "os";
import * as path from "path";
import { afterAll, beforeAll, describe, expect, it } from "vitest";
import { staticRoutes } from "../src/api/routes/static";
import { ApiServer } from "../src/api/server";

const TOKEN = "t".repeat(32);
let api: ApiServer, helper: http.Server, port = 0, helperPort = 0;
const seen: { url?: string; range?: string; token?: string } = {};

function req(p: string, o: { method?: string; body?: any; token?: string; host?: string; headers?: any } = {}) {
  return new Promise<{ status: number; body: string; headers: http.IncomingHttpHeaders }>((resolve, reject) => {
    const r = http.request({ host: "127.0.0.1", port, path: p, method: o.method || "GET",
      headers: { host: o.host || `127.0.0.1:${port}`, ...(o.token ? { "X-R6PLAYBOOK-Token": o.token } : {}), ...(o.headers || {}) } },
    (res) => { let b = ""; res.on("data", (c) => (b += c)); res.on("end", () => resolve({ status: res.statusCode!, body: b, headers: res.headers })); });
    r.on("error", reject);
    if (o.body !== undefined) r.write(JSON.stringify(o.body));
    r.end();
  });
}

beforeAll(async () => {
  helper = http.createServer((q, s) => {
    seen.url = q.url; seen.range = q.headers.range as string; seen.token = q.headers["x-r6playbook-token"] as string;
    s.writeHead(q.headers.range ? 206 : 200, { "Content-Type": "application/json" });
    s.end(JSON.stringify({ from: "helper", host: q.headers.host }));
  });
  await new Promise<void>((r) => helper.listen(0, "127.0.0.1", () => r()));
  helperPort = (helper.address() as any).port;
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), "r6pb-page-"));
  fs.writeFileSync(path.join(dir, "page.html"), "<script>const TOKEN='__TOKEN__'</script>");
  fs.mkdirSync(path.join(dir, "vendor"));
  fs.writeFileSync(path.join(dir, "vendor", "gridstack.min.css"), "x".repeat(100));
  api = new ApiServer(TOKEN, () => `http://127.0.0.1:${helperPort}`, () => {});
  staticRoutes(api, dir, TOKEN);
  api.on("POST", "/api/echo", (r) => ({ got: r.body }));
  await api.listen(0);
  port = (api as any).server.address().port;
});
afterAll(() => { api.close(); helper.close(); });

describe("the app's API", () => {
  it("serves the page with the token", async () => {
    const r = await req("/");
    expect(r.status).toBe(200);
    expect(r.body).toContain(TOKEN);
    expect(r.body).not.toContain("__TOKEN__");
  });
  it("only answers this PC (no DNS rebinding)", async () => {
    expect((await req("/", { host: "evil.example" })).status).toBe(403);
  });
  it("needs the token for changes", async () => {
    expect((await req("/api/echo", { method: "POST", body: { a: 1 } })).status).toBe(403);
    const r = await req("/api/echo", { method: "POST", body: { a: 1 }, token: TOKEN });
    expect(JSON.parse(r.body)).toEqual({ got: { a: 1 } });
  });
  it("serves the vendor files with ranges, and nothing else from that folder", async () => {
    const r = await req("/vendor/gridstack.min.css", { headers: { range: "bytes=10-19" } });
    expect(r.status).toBe(206);
    expect(r.body).toBe("x".repeat(10));
    expect((await req("/vendor/%2e%2e%2fpage.html")).status).toBe(404);   // only the listed files
  });
  it("passes what isn't ported to the helper, with its own host, the token and ranges", async () => {
    const r = await req("/api/matches?x=1", { token: TOKEN, headers: { range: "bytes=0-9" } });
    expect(r.status).toBe(206);
    expect(JSON.parse(r.body)).toEqual({ from: "helper", host: `127.0.0.1:${helperPort}` });
    expect(seen).toEqual({ url: "/api/matches?x=1", range: "bytes=0-9", token: TOKEN });
  });
});
