import "server-only";
import { setSetting } from "./settings";
import { getExtraAdmins, type ExtraAdmin } from "./session";

const valid = (id: string) => /^\d{5,25}$/.test(id);

export async function addExtraAdmin(id: string, name: string, by: string): Promise<ExtraAdmin[]> {
  const list = await getExtraAdmins();
  if (!valid(id)) return list;
  const rest = list.filter((a) => a.id !== id);
  const next = [...rest, { id, name: name.slice(0, 80) || id, by: by.slice(0, 80), at: new Date().toISOString() }];
  await setSetting("extraAdmins", next);
  return next;
}

export async function removeExtraAdmin(id: string): Promise<ExtraAdmin[]> {
  const next = (await getExtraAdmins()).filter((a) => a.id !== id);
  await setSetting("extraAdmins", next);
  return next;
}
