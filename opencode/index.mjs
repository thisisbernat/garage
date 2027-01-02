import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const PLUGIN_ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const SKILLS_DIR = path.join(PLUGIN_ROOT, "skills");

const YAML_SIMPLE_ESCAPES = {
  "0": "\0",
  a: "\x07",
  b: "\b",
  t: "\t",
  "\t": "\t",
  n: "\n",
  v: "\v",
  f: "\f",
  r: "\r",
  e: "\x1b",
  " ": " ",
  '"': '"',
  "/": "/",
  "\\": "\\",
  N: "\u0085",
  _: "\u00a0",
  L: "\u2028",
  P: "\u2029",
};
const YAML_HEX_ESCAPES = { x: 2, u: 4, U: 8 };
const YAML_NON_PRINTABLE_RE = /[^\t\n\r\x20-\x7e\x85\xa0-\ud7ff\ue000-\ufffd\u{10000}-\u{10ffff}]/u;

function parseYamlScalar(raw) {
  if (YAML_NON_PRINTABLE_RE.test(raw)) return "";
  const s = raw.replace(/^[ \t]+|[ \t]+$/g, "");
  if (!s || s.startsWith("#")) return "";
  if (s[0] === "'") {
    let out = "";
    for (let i = 1; i < s.length; i++) {
      if (s[i] === "'") {
        if (i + 1 < s.length && s[i + 1] === "'") {
          out += "'";
          i++;
          continue;
        }
        const rest = s.slice(i + 1);
        if (rest && !/^[ \t]+(?:#.*)?$/.test(rest)) return "";
        return out;
      }
      out += s[i];
    }
    return "";
  }
  if (s[0] === '"') {
    let out = "";
    for (let i = 1; i < s.length; i++) {
      const ch = s[i];
      if (ch === "\\") {
        if (i + 1 >= s.length) return "";
        const nxt = s[i + 1];
        if (Object.prototype.hasOwnProperty.call(YAML_SIMPLE_ESCAPES, nxt)) {
          out += YAML_SIMPLE_ESCAPES[nxt];
          i++;
          continue;
        }
        if (Object.prototype.hasOwnProperty.call(YAML_HEX_ESCAPES, nxt)) {
          const width = YAML_HEX_ESCAPES[nxt];
          const hex = s.slice(i + 2, i + 2 + width);
          if (hex.length !== width || !/^[0-9a-fA-F]+$/.test(hex)) return "";
          const cp = parseInt(hex, 16);
          if (cp > 0x10ffff || (cp >= 0xd800 && cp <= 0xdfff)) return "";
          out += String.fromCodePoint(cp);
          i += 1 + width;
          continue;
        }
        return "";
      }
      if (ch === '"') {
        const rest = s.slice(i + 1);
        if (rest && !/^[ \t]+(?:#.*)?$/.test(rest)) return "";
        return out;
      }
      out += ch;
    }
    return "";
  }
  for (let i = 1; i < s.length; i++) {
    if (s[i] === "#" && (s[i - 1] === " " || s[i - 1] === "\t")) {
      return s.slice(0, i).replace(/[ \t]+$/, "");
    }
  }
  return s;
}

function parseFrontmatter(content) {
  const match = content.match(/^---[ \t]*\r?\n([\s\S]*?)\r?\n---[ \t]*(?:\r?\n|$)/);
  if (!match) return {};
  const result = {};
  for (const line of match[1].split(/\r?\n/)) {
    const kv = line.match(/^([a-zA-Z0-9_-]+):(?=[ \t]|$)([^]*)$/);
    if (!kv) continue;
    result[kv[1]] = parseYamlScalar(kv[2]);
  }
  return result;
}

function stripFrontmatter(content) {
  return content.replace(/^---[ \t]*\r?\n[\s\S]*?\r?\n---[ \t]*(?:\r?\n+|$)/, "");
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
