/** An operator and the secondary gadget they picked (a port of operators.Loadout and loadout()). */
import { operators } from "../core/gameData";
import { opSlug } from "../core/profile";

export interface Loadout {
  operator: string; name: string; side: string; gadget: string | null; gadget_category: string | null; unique: string | null; unique_category: string | null;
}

/** Raises for an unknown operator or a gadget the operator can't take. */
export function loadout(operator: string, gadget: string | null = null): Loadout {
  const d = operators(), key = opSlug(operator);
  const side = key in d.attackers ? "attack" : "defense";
  const op = d.attackers[key] || d.defenders[key];
  if (!op) throw new Error(`unknown operator '${operator}'`);
  if (gadget !== null) {
    const m = (op.gadgets || []).filter((g: string) => g.toLowerCase() === gadget!.toLowerCase());
    if (!m.length) throw new Error(`${op.name} can't take '${gadget}'`);
    gadget = m[0];
  }
  const cats = side === "attack" ? d.gadgets : d.defender_gadgets;
  return { operator: key, name: op.name, side, gadget, gadget_category: gadget ? cats[gadget!] ?? null : null, unique: op.unique ?? null, unique_category: op.unique_category ?? null };
}
