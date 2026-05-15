import { spawn } from "node:child_process";
import { existsSync } from "node:fs";
import { mkdir, readFile, writeFile } from "node:fs/promises";
import path from "node:path";
import { fileURLToPath } from "node:url";

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const demoRoot = path.resolve(__dirname, "..");
const projectRoot = path.resolve(demoRoot, "..");
const configPath = path.resolve(
  demoRoot,
  process.env.LOCAL_SOURCES_CONFIG_PATH || "../config/demo_local_sources.json",
);
const generatedRoot = path.resolve(demoRoot, ".local-tile-server");
const mapPort = Number(process.env.PORT || 5173);
const mbtilesPort = Number(process.env.MBTILES_PORT || 5174);
const pmtilesBasePort = Number(process.env.PMTILES_PORT || 5175);
const host = process.env.LOCAL_TILE_HOST || "localhost";
const children = new Set();

function localBin(name) {
  const extension = process.platform === "win32" ? ".cmd" : "";
  return path.resolve(demoRoot, "node_modules", ".bin", `${name}${extension}`);
}

function quoteWindowsArg(arg) {
  return `"${arg.replaceAll('"', '""')}"`;
}

function normalizeSourceId(sourceId) {
  const normalized = sourceId.replaceAll("\\", "/").replace(/^\/+|\/+$/g, "");

  if (!normalized || normalized.includes("..")) {
    throw new Error(`Invalid local source id: ${sourceId}`);
  }

  return normalized;
}

function resolveSourcePath(sourcePath) {
  return path.isAbsolute(sourcePath)
    ? path.normalize(sourcePath)
    : path.resolve(projectRoot, sourcePath);
}

function toConfigPath(filePath) {
  return path.relative(projectRoot, filePath).replaceAll("\\", "/");
}

async function readLocalSourcesConfig() {
  if (!existsSync(configPath)) {
    return {};
  }

  const rawConfig = JSON.parse(await readFile(configPath, "utf8"));

  if (!rawConfig || Array.isArray(rawConfig) || typeof rawConfig !== "object") {
    throw new Error("demo_local_sources.json must be an object of source id to file path entries.");
  }

  const sources = {};

  for (const [sourceId, sourcePath] of Object.entries(rawConfig)) {
    if (typeof sourcePath !== "string") {
      throw new Error(`Local source "${sourceId}" must point to a string file path.`);
    }

    const id = normalizeSourceId(sourceId);
    const filePath = resolveSourcePath(sourcePath);
    const extension = path.extname(filePath).toLowerCase();

    if (extension !== ".mbtiles" && extension !== ".pmtiles") {
      throw new Error(`Local source "${sourceId}" must be a .mbtiles or .pmtiles file.`);
    }

    if (!existsSync(filePath)) {
      throw new Error(`Local source file does not exist: ${filePath}`);
    }

    sources[id] = {
      id,
      path: filePath,
      extension,
    };
  }

  return sources;
}

function spawnProcess(label, command, args, options = {}) {
  const usesCmdShim = process.platform === "win32" && command.toLowerCase().endsWith(".cmd");
  const spawnCommand = usesCmdShim ? process.env.ComSpec || "cmd.exe" : command;
  const spawnArgs = usesCmdShim
    ? ["/d", "/c", `call ${[command, ...args].map(quoteWindowsArg).join(" ")}`]
    : args;
  const child = spawn(spawnCommand, spawnArgs, {
    cwd: options.cwd || demoRoot,
    env: {
      ...process.env,
      ...options.env,
    },
    shell: false,
    stdio: ["ignore", "pipe", "pipe"],
    windowsVerbatimArguments: usesCmdShim,
  });

  children.add(child);
  child.stdout.on("data", (chunk) => process.stdout.write(`[${label}] ${chunk}`));
  child.stderr.on("data", (chunk) => process.stderr.write(`[${label}] ${chunk}`));
  child.on("error", (error) => {
    console.error(`[${label}] failed to start: ${error.message}`);
    shutdown(1);
  });
  child.on("exit", (code, signal) => {
    children.delete(child);

    if (!shuttingDown && code !== 0) {
      console.error(`[${label}] exited with ${signal || code}`);
      shutdown(code || 1);
    }
  });

  return child;
}

async function writeMbtilesConfig(mbtilesSources) {
  await mkdir(generatedRoot, { recursive: true });

  const config = {
    options: {
      paths: {
        root: projectRoot.replaceAll("\\", "/"),
        fonts: "",
        sprites: "",
        styles: "",
        mbtiles: "",
      },
      domains: [`${host}:${mbtilesPort}`, `127.0.0.1:${mbtilesPort}`],
      frontPage: false,
      serveAllFonts: false,
      serveAllStyles: false,
      serveStaticMaps: false,
      pbfAlias: "pbf",
    },
    styles: {},
    data: Object.fromEntries(
      mbtilesSources.map((source) => [
        source.id,
        {
          mbtiles: toConfigPath(source.path),
        },
      ]),
    ),
  };

  const mbtilesConfigPath = path.resolve(generatedRoot, "tileserver-gl-light-config.json");
  await writeFile(mbtilesConfigPath, `${JSON.stringify(config, null, 2)}\n`);
  return mbtilesConfigPath;
}

async function writeSourceMetadata({ mbtilesSources, pmtilesServers }) {
  await mkdir(generatedRoot, { recursive: true });

  const sources = {};

  for (const source of mbtilesSources) {
    sources[source.id] = {
      type: "mbtiles",
      path: source.path,
      tilejson: `http://${host}:${mbtilesPort}/data/${source.id}.json`,
    };
  }

  for (const server of pmtilesServers) {
    for (const source of server.sources) {
      const fileName = path.basename(source.path);
      const url = `http://${host}:${server.port}/${encodeURIComponent(fileName)}`;
      sources[source.id] = {
        type: "pmtiles",
        path: source.path,
        url,
        maplibreUrl: `pmtiles://${url}`,
      };
    }
  }

  const metadataPath = path.resolve(generatedRoot, "local-sources.json");
  await writeFile(
    metadataPath,
    `${JSON.stringify(
      {
        config: configPath,
        sources,
      },
      null,
      2,
    )}\n`,
  );
}

function groupPmtilesByDirectory(pmtilesSources) {
  const groups = new Map();

  for (const source of pmtilesSources) {
    const directory = path.dirname(source.path);

    if (!groups.has(directory)) {
      groups.set(directory, []);
    }

    groups.get(directory).push(source);
  }

  return Array.from(groups.entries()).map(([directory, sources], index) => ({
    directory,
    sources,
    port: pmtilesBasePort + index,
  }));
}

function printLocalSources({ mbtilesSources, pmtilesServers }) {
  console.log(`Map preview: http://${host}:${mapPort}`);

  if (mbtilesSources.length > 0) {
    console.log(`MBTiles server: http://${host}:${mbtilesPort}`);

    for (const source of mbtilesSources) {
      console.log(`  ${source.id}: http://${host}:${mbtilesPort}/data/${source.id}.json`);
    }
  }

  for (const server of pmtilesServers) {
    console.log(`PMTiles static server: http://${host}:${server.port} -> ${server.directory}`);

    for (const source of server.sources) {
      const fileName = encodeURIComponent(path.basename(source.path));
      console.log(`  ${source.id}: pmtiles://http://${host}:${server.port}/${fileName}`);
    }
  }

  if (mbtilesSources.length === 0 && pmtilesServers.length === 0) {
    console.log("No local tile sources configured.");
  }
}

async function main() {
  const sources = await readLocalSourcesConfig();
  const sourceList = Object.values(sources);
  const mbtilesSources = sourceList.filter((source) => source.extension === ".mbtiles");
  const pmtilesSources = sourceList.filter((source) => source.extension === ".pmtiles");
  const pmtilesServers = groupPmtilesByDirectory(pmtilesSources);

  await writeSourceMetadata({ mbtilesSources, pmtilesServers });

  spawnProcess("site", process.execPath, ["server.js"], {
    env: {
      PORT: String(mapPort),
    },
  });

  if (mbtilesSources.length > 0) {
    const mbtilesConfigPath = await writeMbtilesConfig(mbtilesSources);
    spawnProcess("mbtiles", localBin("tileserver-gl"), [
      "--config",
      mbtilesConfigPath,
      "--port",
      String(mbtilesPort),
      "--public_url",
      `http://${host}:${mbtilesPort}`,
    ]);
  }

  for (const server of pmtilesServers) {
    spawnProcess("pmtiles", localBin("http-server"), [
      server.directory,
      "--port",
      String(server.port),
      "--cors",
      "--silent",
    ]);
  }

  printLocalSources({ mbtilesSources, pmtilesServers });
}

let shuttingDown = false;

function shutdown(exitCode = 0) {
  if (shuttingDown) {
    return;
  }

  shuttingDown = true;

  for (const child of children) {
    child.kill();
  }

  setTimeout(() => process.exit(exitCode), 250);
}

process.on("SIGINT", () => shutdown(0));
process.on("SIGTERM", () => shutdown(0));

main().catch((error) => {
  console.error(error.message);
  shutdown(1);
});
