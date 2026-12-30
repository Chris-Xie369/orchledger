// Exercise both registration APIs without requiring a model account.
import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import { fileURLToPath } from "node:url";
import plugin from "../index.js";

const expected = ["boost", "orchestrator", "route", "swarm", "teamwork"];
const { config } = await plugin.server();
const prefs = { skills: { paths: ["/other"] } };
config(prefs);
config(prefs);
assert.deepEqual(prefs.skills.paths, ["/other", fileURLToPath(new URL("../skills/", import.meta.url))]);

const items = new Map();
const editor = {
  get: (id) => items.get(id),
  list: () => [...items.values()],
  add(skill) {
    assert.ok(!items.has(skill.id));
    items.set(skill.id, skill);
  },
};
const context = { skill: { transform: (fn) => fn(editor) } };
await plugin.setup(context);
await plugin.setup(context);
assert.deepEqual(editor.list().map((s) => s.name).sort(), expected);
for (const skill of items.values()) {
  const source = (await readFile(skill.path, "utf8")).replace(/\r\n/g, "\n");
  assert.equal(skill.id, "orchledger:" + skill.name);
  assert.ok(skill.description && source.endsWith("\n---\n" + skill.content));
}
items.clear();
items.set("existing:route", { id: "existing:route", name: "route" });
await plugin.setup(context);
assert.ok(items.has("existing:route") && !items.has("orchledger:route"));
assert.equal(items.size, expected.length);
console.log("OpenCode V1/V2 registration, content and name conflicts passed.");
