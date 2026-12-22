// Starts the flib installed on this Mac as `flib mcp` and connects it to the app that
// opened this bundle. The bundle holds no copy of flib: only this file runs from it.
//
// Node's standard library only, no network, no shell: flib is started by its absolute
// path with a fixed argument list. PATH is not searched, because apps started from the
// Dock do not have the one of your terminal.
//
// Arguments (manifest.json): --flib PATH and --config PATH, both optional. An option
// left empty in the app may arrive as "" or as its unreplaced "${user_config...}".
import { spawn } from "node:child_process";
import { accessSync, constants, statSync } from "node:fs";
import { homedir } from "node:os";
import { isAbsolute, join } from "node:path";
import { createInterface } from "node:readline";

const PREFIXES = ["/opt/homebrew", "/usr/local"]; // Homebrew: Apple silicon, Intel
const FLAGS = ["--flib", "--config"];
const DOCS = "https://luizpereiradev.github.io/file-librarian/mcp/";

function option(flag) {
  const at = process.argv.indexOf(flag);
  const value = at < 0 ? undefined : process.argv[at + 1];
  if (!value || FLAGS.includes(value) || value.startsWith("${user_config.")) return null;
  return value;
}

function isProgram(path) {
  try {
    accessSync(path, constants.X_OK);
    return statSync(path).isFile();
  } catch {
    return false;
  }
}

// Say what is wrong in the app's log, and as the answer to its first request.
function fail(message) {
  console.error(`file-librarian: ${message}`);
  process.exitCode = 1;
  const lines = createInterface({ input: process.stdin });
  lines.on("close", () => process.exit(1));
  lines.on("line", (line) => {
    let id;
    try {
      id = JSON.parse(line).id;
    } catch {
      return;
    }
    if (id === undefined) return;
    const error = { code: -32000, message };
    const answer = JSON.stringify({ jsonrpc: "2.0", id, error });
    process.stdout.write(`${answer}\n`, () => process.exit(1));
  });
}

function serve(flib, args) {
  // Pipes, not inherited streams: the app may run this file in a process of its own
  // kind, where only process.stdin and process.stdout reach it.
  const child = spawn(flib, args, { stdio: ["pipe", "pipe", "pipe"] });
  let started = false;
  child.on("spawn", () => {
    started = true;
    process.stdin.pipe(child.stdin);
  });
  child.stdin.on("error", () => {}); // flib ended first: "close" below reports it
  child.stdout.pipe(process.stdout, { end: false });
  child.stderr.pipe(process.stderr, { end: false });
  child.on("error", (error) => {
    if (!started) fail(`${flib} could not be started: ${error.message}`);
  });
  child.on("close", (code) => {
    if (started) process.stdout.write("", () => process.exit(code ?? 1));
  });
  for (const signal of ["SIGINT", "SIGTERM", "SIGHUP"]) {
    process.on(signal, () => child.kill(signal));
  }
  process.on("exit", () => child.kill());
}

function main() {
  const chosen = option("--flib");
  const config = option("--config");
  for (const [name, path] of [["flib program", chosen], ["configuration file", config]]) {
    if (path !== null && !isAbsolute(path)) {
      return fail(`the ${name} in this extension's settings must be a full path: ${path}`);
    }
  }
  if (chosen !== null && !isProgram(chosen)) {
    return fail(`there is no flib program at ${chosen}, the path in this extension's settings.`);
  }
  const places = [
    ...PREFIXES.map((prefix) => join(prefix, "bin", "flib")),
    join(homedir(), ".local", "bin", "flib"), // scripts/install.sh
  ];
  const flib = chosen ?? places.find(isProgram);
  if (flib === undefined) {
    return fail(
      `flib is not installed (looked for ${places.join(", ")}). Install it with ` +
        "`brew install luizpereiradev/tap/flib`, or, if it is somewhere else, put the path " +
        `\`command -v flib\` prints in this extension's settings. More: ${DOCS}`,
    );
  }
  serve(flib, ["mcp", ...(config === null ? [] : ["--config", config])]);
}

main();
