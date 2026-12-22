// Starts the flib installed on this Mac as `flib mcp` and connects it to the app that
// opened this bundle. The bundle holds no copy of flib: only this file runs from it.
//
// Node's standard library only, no network, no shell: flib is started by its absolute
// path with a fixed argument list. PATH is not searched, because apps started from the
// Dock do not have the one of your terminal.
//
// flib gets this process's environment without the variables that make Python, the
// dynamic linker or Node load other code (PYTHON*, DYLD_*, NODE_OPTIONS).
//
// Arguments (manifest.json): --flib PATH and --config PATH, both optional. An option
// left empty in the app may arrive as "", "null", "undefined" or its unreplaced
// "${user_config...}".
import { spawn } from "node:child_process";
import { accessSync, constants, statSync } from "node:fs";
import { homedir } from "node:os";
import { isAbsolute, join } from "node:path";

const PREFIXES = ["/opt/homebrew", "/usr/local"]; // Homebrew: Apple silicon, Intel
const FLAGS = ["--flib", "--config"];
const UNSET = ["", "null", "undefined", ...FLAGS];
const LOADS_CODE = /^(PYTHON|DYLD_|NODE_OPTIONS$)/;
const MAX_REQUEST = 64 * 1024; // bytes read after a failed start, at most
const FINISH_MS = 5000; // for flib to end by itself once the app closes its input
const STOP_MS = 2000; // for flib to end after a signal, before SIGKILL
const DOCS = "https://luizpereiradev.github.io/file-librarian/mcp/";

function option(flag) {
  const at = process.argv.indexOf(flag);
  const value = at < 0 ? undefined : process.argv[at + 1];
  if (value === undefined || UNSET.includes(value)) return null;
  return value.startsWith("${user_config.") ? null : value;
}

function isProgram(path) {
  try {
    accessSync(path, constants.X_OK);
    return statSync(path).isFile();
  } catch {
    return false;
  }
}

// The JSON-RPC answer to `line`, or null when it is not a request.
function refusal(line, message) {
  try {
    const { id, method } = JSON.parse(line);
    if (typeof method !== "string" || !["string", "number"].includes(typeof id)) return null;
    return JSON.stringify({ jsonrpc: "2.0", id, error: { code: -32000, message } });
  } catch {
    return null;
  }
}

// Say what is wrong in the app's log, and as the answer to its first request; then end.
function fail(message) {
  console.error(`file-librarian: ${message}`);
  let pending = Buffer.alloc(0);
  let read = 0;
  process.stdout.on("error", () => process.exit(1));
  process.stdin.on("error", () => process.exit(1));
  process.stdin.on("end", () => process.exit(1));
  process.stdin.on("data", function receive(chunk) {
    read += chunk.length;
    pending = Buffer.concat([pending, chunk]);
    for (let end = pending.indexOf(10); end >= 0; end = pending.indexOf(10)) {
      const answer = refusal(pending.toString("utf8", 0, end), message);
      pending = pending.subarray(end + 1);
      if (answer === null) continue;
      process.stdin.off("data", receive);
      process.stdout.write(`${answer}\n`, () => process.exit(1));
      return;
    }
    if (read > MAX_REQUEST) process.exit(1);
  });
}

function serve(flib, args) {
  const kept = Object.entries(process.env).filter(([name]) => !LOADS_CODE.test(name));
  const cannotStart = (error) => fail(`${flib} could not be started: ${error.message}`);
  let child;
  try {
    // Pipes, not inherited streams: the app may run this file in a process of its own
    // kind, where only process.stdin and process.stdout reach it.
    child = spawn(flib, args, {
      env: Object.fromEntries(kept),
      stdio: ["pipe", "pipe", "pipe"],
    });
  } catch (error) {
    return cannotStart(error); // e.g. an empty file, or a program for another processor
  }
  child.on("error", (error) => {
    if (child.pid === undefined) cannotStart(error);
  });
  // Only once flib runs: until then, and after a failed start, signals end this process.
  child.on("spawn", () => connect(child));
}

function connect(child) {
  // Ask flib to end, and make it end if it does not.
  const stop = (signal) => {
    child.kill(signal);
    setTimeout(() => child.kill("SIGKILL"), STOP_MS);
  };
  for (const signal of ["SIGINT", "SIGTERM", "SIGHUP"]) {
    process.on(signal, () => stop(signal));
  }
  process.on("exit", () => child.kill("SIGKILL")); // nothing if it already ended

  child.stdin.on("error", () => {}); // flib ended first: "exit" below reports it
  process.stdout.on("error", () => stop("SIGTERM")); // the app is gone
  process.stdin.on("end", () => setTimeout(() => stop("SIGTERM"), FINISH_MS));
  process.stdin.pipe(child.stdin);
  child.stdout.pipe(process.stdout, { end: false });
  child.stderr.pipe(process.stderr, { end: false });

  // The app may keep its side open, so end here once flib has: after its last output, or
  // a moment later if something it started still holds its output open.
  child.on("exit", (code) => {
    const end = () => process.exit(code ?? 1); // no code: a signal ended it
    child.on("close", () => process.stdout.write("", end));
    setTimeout(end, STOP_MS);
  });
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
