import "server-only";
import { listFlowers } from "./data";
import { buildWorkbook } from "./excel";

export async function exportWorkbook() {
  const flowers = await listFlowers();
  return buildWorkbook(flowers.map((f) => ({
    name: f.name, points: f.points, trackable: f.trackable, rarity: f.rarity,
    owners: f.owners.map((o) => ({ server: o.server, name: o.name })),
  })));
}
