import { readFileSync, writeFileSync } from "node:fs";

const target = process.argv[2];

if (!target) throw new Error("Expected the generated file path.");

const source = readFileSync(target, "utf8");
const normalized = source.replace(/[\t ]+$/gm, "");

if (normalized !== source) writeFileSync(target, normalized, "utf8");
