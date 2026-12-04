/** The Playbook, Profile and Tips routes (r6playbook/app/server.py), answered from api/coach.ts. */
import * as playbook from "../../core/playbook";
import * as profile from "../../core/profile";
import { UserError } from "../../core/errors";
import * as coach from "../coach";
import * as boards from "../../core/boards";
import * as inbox from "../../core/inbox";
import { ApiServer, HttpError, sendFile } from "../server";

export function coachRoutes(api: ApiServer, c: coach.Ctx, log: (l: string) => void = () => {}): void {
  api.on("GET", "/api/playbook", (req) => coach.playbookView(c, req.query.get("map"), req.query.get("side"), req.query.get("site")));
  api.on("GET", "/api/playbook/thread", (req) => coach.teamPlayThread(c, req.query.get("play") || ""));
  api.on("GET", "/api/profile", () => coach.profileView(c));
  api.on("POST", "/api/profile", (req) => {
    profile.save(req.body || {}, c.profile);
    return coach.profileView(c);
  });
  api.on("GET", "/api/tips", () => coach.tips(c));
  const b = (req: any) => req.body || {};
  const id = (req: any) => String(b(req).id || "");
  const post: Record<string, (req: any) => any> = {
    "/api/playbook/call": (req) => coach.playCall(c, b(req)),
    "/api/playbook/uncall": (req) => ({ removed: playbook.uncall(id(req), coach.playCalls(c)) }),
    "/api/playbook/save": (req) => playbook.save(b(req).play || {}, coach.playStore(c)),
    "/api/playbook/remove": (req) => ({ removed: playbook.remove(id(req), coach.playStore(c)) }),
    "/api/playbook/team/share": (req) => coach.teamPlayShare(c, b(req).play || {}),
    "/api/playbook/team/remove": (req) => ({ removed: coach.teamPlayRemove(c, id(req)) }),
    "/api/playbook/team/comment": (req) => coach.teamPlayComment(c, b(req)),
    "/api/playbook/team/decide": (req) => coach.teamPlayDecide(c, b(req)),
    "/api/playbook/team/comment/edit": (req) => coach.teamPlayCommentEdit(c, b(req)),
    "/api/playbook/team/comment/delete": (req) => ({ removed: coach.teamPlayCommentDelete(c, b(req)) }),
    "/api/playbook/team/comment/mark": (req) => coach.teamPlayCommentMark(c, b(req)),
    "/api/playbook/favorite": (req) => {
      const pid = id(req), on = Boolean(b(req).on);
      if (on && !coach.playUses(c).plays.some((p) => p.id === pid)) throw new UserError("no such play");
      return { favorites: playbook.setFavorite(pid, on, coach.playStore(c)) };
    },
    "/api/caller/order": (req) => {
      const cur = playbook.favorites(coach.playStore(c));
      const want = (b(req).ids || []).map(String).filter((i: string) => cur.includes(i));
      const order = [...new Set([...want, ...cur])];
      playbook.setFavorites(order, coach.playStore(c));
      return { favorites: order };
    },
  };
  for (const [p, fn] of Object.entries(post)) api.on("POST", p, fn);
  // the play inbox
  api.on("GET", "/api/inbox", () => coach.inboxView(c));
  api.on("POST", "/api/inbox/import", (req) => coach.inboxImport(c, b(req), log));
  api.on("POST", "/api/inbox/add", (req) => coach.inboxAdd(c, b(req)));
  api.on("POST", "/api/inbox/discard", (req) => coach.inboxDiscard(c, b(req)));
  api.on("POST", "/api/inbox/remove", (req) => ({ removed: inbox.remove(coach.inboxStore(c), String(b(req).id || "")) }));
  api.on("POST", "/api/inbox/*", () => {
    throw new HttpError(404, "not found");
  });
  // strat boards and blueprints
  const q = (req: any, k: string) => req.query.get(k) || "";
  api.on("GET", "/api/board", (req) => coach.boardGet(c, q(req, "play"), q(req, "map") || null));
  api.on("GET", "/api/board/img", (req, res) => {
    const f = coach.boardImageFile(c, q(req, "play"), q(req, "map") || null, q(req, "name"));
    if (!f) throw new HttpError(404, "no picture");
    sendFile(req.raw, res, f, "image/jpeg");
  });
  api.on("GET", "/api/blueprints", () => coach.blueprintsView(c));
  api.on("GET", "/api/blueprints/img", (req, res) => {
    const f = boards.imageFile(coach.blueprintDir(c), q(req, "name"));
    if (!f) throw new HttpError(404, "no picture");
    sendFile(req.raw, res, f, "image/jpeg");
  });
  api.on("POST", "/api/board/save", (req) => coach.boardSave(c, b(req)));
  api.on("POST", "/api/board/image", (req) => coach.boardImage(c, b(req)));
  api.on("POST", "/api/blueprints/match", (req) => coach.blueprintsMatch(c, b(req).names || []));
  api.on("POST", "/api/blueprints/add", (req) => boards.bpAdd(coach.blueprintDir(c), String(b(req).map || ""), String(b(req).floor || ""), String(b(req).data || "")));
  api.on("POST", "/api/blueprints/remove", (req) => {
    boards.bpRemove(coach.blueprintDir(c), String(b(req).map || ""), b(req).floor || null);
    return coach.blueprintsView(c);
  });
  api.on("POST", "/api/playbook/*", () => {
    throw new HttpError(404, "not found");
  });
}
