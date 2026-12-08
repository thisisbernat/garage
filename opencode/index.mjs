import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const PLUGIN_ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const SKILLS_DIR = path.join(PLUGIN_ROOT, "skills");

function parseFrontmatter(content) {
  const match = content.match(/^---\r?\n([\s\S]*?)\r?\n---/);
  if (!match) return {};
  const result = {};
  for (const line of match[1].split(/\r?\n/)) {
    const kv = line.match(/^([a-zA-Z0-9_-]+):\s*(.*)$/);
    if (!kv) continue;
    let value = kv[2].trim();
    if (
      (value.startsWith('"') && value.endsWith('"')) ||
      (value.startsWith("'") && value.endsWith("'"))
    ) {
      value = value.slice(1, -1);
    }
    result[kv[1]] = value;
  }
  return result;
}

function stripFrontmatter(content) {
  return content.replace(/^---\r?\n[\s\S]*?\r?\n---\r?\n*/, "");
}

function discoverSkills() {
  if (!fs.existsSync(SKILLS_DIR)) return [];
  const entries = fs.readdirSync(SKILLS_DIR, { withFileTypes: true });
  const skills = [];
  for (const entry of entries) {
    if (!entry.isDirectory()) continue;
    const skillDir = path.join(SKILLS_DIR, entry.name);
    const skillMd = path.join(skillDir, "SKILL.md");
    if (!fs.existsSync(skillMd)) continue;
    const raw = fs.readFileSync(skillMd, "utf8");
    const meta = parseFrontmatter(raw);
    skills.push({
      name: meta.name || entry.name,
      description: meta.description || `Run the garage:${entry.name} workflow.`,
      location: skillMd,
      content: stripFrontmatter(raw),
    });
  }
  return skills.sort((a, b) => a.name.localeCompare(b.name));
}

export const GaragePlugin = {
  id: "garage",
  async setup(ctx) {
    const skills = discoverSkills();
    await ctx.skill.transform((draft) => {
      for (const skill of skills) {
        const record = {
          id: `garage:${skill.name}`,
          name: `garage:${skill.name}`,
          description: skill.description,
          path: skill.location,
          content: skill.content,
        };
        if (typeof draft.add === "function") {
          draft.add(record);
        } else if (typeof draft.source === "function") {
          draft.source({
            type: "embedded",
            skill: {
              name: record.name,
              description: record.description,
              slash: true,
              location: record.path,
              content: record.content,
            },
          });
        }
      }
    });

    if (ctx.command && typeof ctx.command.transform === "function") {
      await ctx.command.transform((draft) => {
        if (typeof draft.add !== "function") return;
        for (const skill of skills) {
          const skillDir = path.dirname(skill.location);
          draft.add({
            name: `garage:${skill.name}`,
            description: skill.description,
            template:
              `Load and follow the skill instructions at ${skill.location} ` +
              `(base directory: ${skillDir}).\n\n` +
              `Arguments: $ARGUMENTS`,
          });
        }
      });
    }
  },
};

export default GaragePlugin;
