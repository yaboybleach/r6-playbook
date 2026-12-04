/**
 * The page and the libraries it uses (r6playbook/app/server.py: "/" and "/vendor/"), now served by
 * the app: the page gets the token the app's API checks.
 */
import * as fs from "fs";
import * as path from "path";
import { ApiServer, HttpError, send, sendFile } from "../server";

const VENDOR: Record<string, string> = {
  "gridstack-all.js": "text/javascript; charset=utf-8",
  "gridstack.min.css": "text/css; charset=utf-8",
};

export function staticRoutes(api: ApiServer, pageDir: string, token: string): void {
  api.on("GET", "/", (_req, res) => {
    const html = fs.readFileSync(path.join(pageDir, "page.html"), "utf8").replace("__TOKEN__", token);
    send(res, 200, html, "text/html; charset=utf-8");
  });
  api.on("GET", "/index.html", (_req, res) => {
    const html = fs.readFileSync(path.join(pageDir, "page.html"), "utf8").replace("__TOKEN__", token);
    send(res, 200, html, "text/html; charset=utf-8");
  });
  api.on("GET", "/vendor/*", (req, res) => {
    const name = req.path.slice("/vendor/".length);
    if (!(name in VENDOR)) throw new HttpError(404, "not found");
    sendFile(req.raw, res, path.join(pageDir, "vendor", name), VENDOR[name]);
  });
}
