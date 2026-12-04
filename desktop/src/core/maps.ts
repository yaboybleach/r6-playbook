/** Map names as the game spells them (r6playbook.callouts.MAP_NAMES), map_title, and the links
 * to each map's floor plans on Stratbook (r6playbook.maplinks). */
import { pyTitle } from "./py";

export const MAP_NAMES = ["Bank", "Border", "Calypso Casino", "Chalet", "Close Quarter", "Clubhouse", "Coastline", "Consulate", "Emerald Plains",
  "Favela", "Fortress", "Hereford Base", "House", "Kafe Dostoyevsky", "Kanal", "Lair", "Nighthaven Labs", "Oregon", "Outback",
  "Presidential Plane", "Skyscraper", "Stadium Alpha", "Stadium Bravo", "Theme Park", "Tower", "Villa", "Yacht"];
const slug = (s: string) => s.toLowerCase().replace(/[^a-z0-9]/g, "");

/** 'calypsocasino' -> 'Calypso Casino' (the game's spelling when it's a known map). */
export function mapTitle(s: any): string {
  if (!s) return "Unknown map";
  return MAP_NAMES.find((n) => slug(n) === slug(String(s))) || pyTitle(String(s));
}


const STRATBOOK = "https://stratbook.gg/maps/";
const SLUGS: Record<string, string> = {
  bank: "bank", border: "border", calypsocasino: "casino", chalet: "chalet", clubhouse: "clubhouse", coastline: "coastline", consulate: "consulate",
  fortress: "fortress", kafedostoyevsky: "kafe-dostoyevsky", kafe: "kafe-dostoyevsky", kanal: "kanal", lair: "lair", nighthavenlabs: "nighthaven-labs",
  oregon: "oregon", outback: "outback", skyscraper: "skyscraper", themepark: "theme-park", villa: "villa",
};
export function stratbook(map: any): string | null {
  const slug = SLUGS[String(map || "").toLowerCase().replace(/[^a-z0-9]/g, "")];
  return slug ? STRATBOOK + slug : null;
}

