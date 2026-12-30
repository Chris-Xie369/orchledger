// OpenCode V1 reads skill directories. V2 registers the same Markdown
// through its skill domain. Neither entry loads the optional guard.
import { readFile } from "node:fs/promises";
import { fileURLToPath } from "node:url";

const directory = new URL("./skills/", import.meta.url);
const metadata = new URL("./adapters/opencode/skills.json", import.meta.url);

async function loadSkill([name, description]) {
  const path = fileURLToPath(new URL(name + "/SKILL.md", directory));
  const text = (await readFile(path, "utf8")).replace(/\r\n/g, "\n");
  const [, header, content] = /^---\n([\s\S]*?)\n---\n([\s\S]*)$/.exec(text) ?? [];
  if (!description || !content || !header.includes("name: " + name + "\n")) {
    throw new Error("Unexpected OrchLedger skill format in " + path);
  }
  return { id: "orchledger:" + name, name, description, path, content };
}

export default {
  id: "orchledger",
  async server() {
    return {
      config(config) {
        if (Array.isArray(config.skills)) return;
        config.skills ??= {};
        config.skills.paths ??= [];
        const folder = fileURLToPath(directory);
        if (!config.skills.paths.includes(folder)) config.skills.paths.push(folder);
      },
    };
  },
  async setup(ctx) {
    if (!ctx.skill?.transform) return;
    const descriptions = JSON.parse(await readFile(metadata, "utf8"));
    const skills = await Promise.all(Object.entries(descriptions).map(loadSkill));
    await ctx.skill.transform((editor) => {
      const taken = new Set(editor.list().map((s) => s.name));
      for (const skill of skills) {
        if (!taken.has(skill.name) && !editor.get(skill.id)) editor.add(skill);
      }
    });
  },
};
