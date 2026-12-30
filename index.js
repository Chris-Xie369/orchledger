// OpenCode V1 reads skill directories. V2 registers the same Markdown
// through its skill domain. Neither entry loads the optional guard.
import { readFile } from "node:fs/promises";
import { fileURLToPath } from "node:url";

const directory = new URL("./skills/", import.meta.url);
const names = ["boost", "orchestrator", "route", "swarm", "teamwork"];

async function loadSkill(name) {
  const path = fileURLToPath(new URL(name + "/SKILL.md", directory));
  const text = (await readFile(path, "utf8")).replace(/\r\n/g, "\n");
  const [, header, content] = /^---\n([\s\S]*?)\n---\n([\s\S]*)$/.exec(text) ?? [];
  const description = header?.match(/^description: >-\n  (.+)$/m)?.[1];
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
        config.skills ??= {};
        config.skills.paths ??= [];
        const folder = fileURLToPath(directory);
        if (!config.skills.paths.includes(folder)) config.skills.paths.push(folder);
      },
    };
  },
  async setup(ctx) {
    const skills = await Promise.all(names.map(loadSkill));
    await ctx.skill.transform((editor) => {
      const taken = new Set(editor.list().map((s) => s.name));
      for (const skill of skills) {
        if (!taken.has(skill.name) && !editor.get(skill.id)) editor.add(skill);
      }
    });
  },
};
