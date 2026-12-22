import { readFileSync } from "node:fs";

export function load(path) {
  const text = readFileSync(path, "utf8");
  if (!text) {
    throw new Error("nothing to read in it; name another file");
  }
  return text.split("\n");
}
