/** The Team tab, messages, snapshots, the team folder view, layouts export and the overlay's view
 * (r6playbook/app/server.py routes), answered from api/teamService.ts. */
import { UserError } from "../../core/errors";
import { mapName } from "../../core/gepMatch";
import { pickBan } from "../../core/pickban";
import { stored } from "../../core/replays";
import * as coach from "../coach";
import { ApiServer, HttpError } from "../server";
import * as ts from "../teamService";

export function teamRoutes(api: ApiServer, c: coach.Ctx, log: (l: string) => void): void {
  api.on("GET", "/api/team", () => ts.teamView(c));
  api.on("GET", "/api/team/week", (req) => ts.teamWeek(c, req.query.get("start"), log));
  api.on("GET", "/api/team/film", () => ts.teamFilm(c));
  api.on("GET", "/api/team/focus", () => ts.teamFocus(c));
  api.on("GET", "/api/messages", () => ts.messagesView(c));
  api.on("GET", "/api/snapshot", () => ts.snapshotStatus(c));
  api.on("GET", "/api/teamfolder", () => ts.teamfolderView(c));
  api.on("GET", "/api/layouts", (req) => ts.layoutsView(c, req.query.get("folder")));
  api.on("GET", "/api/overlay", (req) => ts.overlayView(c, req.query.get("map"), req.query.get("side")));
  // the in-game playbook's Pick / Ban panel (core/pickban.ts): the Overwolf app only
  api.on("GET", "/api/pickban", (req) => {
    const raw = req.query.get("map");
    return pickBan(stored(c.replayStore), raw ? mapName(raw) || raw : null, req.query.get("side") === "defense" ? "defense" : "attack");
  });
  const b = (req: any) => req.body || {};
  api.on("POST", "/api/team/save", (req) => ts.teamSave(c, b(req).team || {}));
  api.on("POST", "/api/team/week/send", (req) => ts.teamWeekSend(c, b(req).start));
  api.on("POST", "/api/team/film/*", (req) => ts.filmAction(c, req.path.split("/").pop()!, b(req)));
  api.on("POST", "/api/team/focus/*", (req) => ts.focusAction(c, req.path.split("/").pop()!, b(req)));
  api.on("POST", "/api/messages/send", (req) => ts.messageSend(c, b(req)));
  api.on("POST", "/api/messages/edit", (req) => ts.messageEdit(c, b(req)));
  api.on("POST", "/api/messages/delete", (req) => ({ removed: ts.messageDelete(c, b(req)) }));
  api.on("POST", "/api/messages/read", (req) => ({ unread: ts.messagesMarkRead(c, b(req).ids || []) }));
  api.on("POST", "/api/messages*", () => {
    throw new HttpError(404, "not found");
  });
  api.on("POST", "/api/snapshot/now", () => {
    if (!coach.teamFolder(c)) throw new UserError("choose a snapshot folder first");
    return ts.writeSnapshot(c, true, log);
  });
  api.on("POST", "/api/layouts/export", (req) => ts.layoutsExport(c, b(req).name, b(req).folder || null, b(req).layout, log));
}
