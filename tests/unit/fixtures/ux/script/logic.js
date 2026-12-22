import { readFileSync } from "node:fs";

export function load(path) {
  const text = readFileSync(path, "utf8");
  if (!text) {
    throw new Error("the file is empty; name another one");
  }
  return text.trim().split("\n");
}
