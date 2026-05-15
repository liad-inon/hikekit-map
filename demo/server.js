import { createServer } from "node:http";
import { readFile } from "node:fs/promises";
import { existsSync, watch } from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { validateStyleMin } from "@maplibre/maplibre-gl-style-spec";

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const projectRoot = path.resolve(__dirname, "..");
const port = Number(process.env.PORT || 5173);
const stylePath = path.resolve(
  projectRoot,
  process.env.MAPLIBRE_STYLE_PATH || "config/maplibre_style.json",
);
const localSourcesMetadataPath = path.resolve(__dirname, ".local-tile-server", "local-sources.json");

const contentTypes = {
  ".html": "text/html; charset=utf-8",
  ".js": "text/javascript; charset=utf-8",
  ".css": "text/css; charset=utf-8",
  ".json": "application/json; charset=utf-8",
};
const eventClients = new Set();
let styleStatus = {
  ok: false,
  path: stylePath,
  updatedAt: null,
  error: null,
};
let validateTimer = null;

function send(res, status, body, contentType, cacheControl = "no-store") {
  res.writeHead(status, {
    "content-type": contentType,
    "cache-control": cacheControl,
  });
  res.end(body);
}

function sendJson(res, status, body) {
  send(res, status, JSON.stringify(body, null, 2), contentTypes[".json"]);
}

function sendText(res, status, body) {
  send(res, status, body, "text/plain; charset=utf-8");
}

async function sendStatic(res, fileName) {
  const filePath = path.join(__dirname, "public", fileName);
  const data = await readFile(filePath);
  send(res, 200, data, contentTypes[path.extname(fileName)] || "application/octet-stream");
}

async function sendVendor(res, fileName) {
  const filePath =
    fileName === "pmtiles.js"
      ? path.join(__dirname, "node_modules", "pmtiles", "dist", "pmtiles.js")
      : path.join(__dirname, "node_modules", "maplibre-gl", "dist", fileName);
  const data = await readFile(filePath);
  send(
    res,
    200,
    data,
    contentTypes[path.extname(fileName)] || "application/octet-stream",
    "public, max-age=3600",
  );
}

async function sendStyle(res) {
  if (!styleStatus.ok) {
    sendJson(res, 422, styleStatus);
    return;
  }

  const styleText = await readFile(stylePath, "utf8");
  send(res, 200, styleText, contentTypes[".json"]);
}

async function sendLocalSources(res) {
  if (!existsSync(localSourcesMetadataPath)) {
    sendJson(res, 200, {
      config: path.resolve(projectRoot, "config/demo_local_sources.json"),
      sources: {},
    });
    return;
  }

  const sourcesText = await readFile(localSourcesMetadataPath, "utf8");
  send(res, 200, sourcesText, contentTypes[".json"]);
}

async function validateStyleFile() {
  if (!existsSync(stylePath)) {
    throw new Error(`MapLibre style file not found: ${stylePath}`);
  }

  let style;

  try {
    style = JSON.parse(await readFile(stylePath, "utf8"));
  } catch (error) {
    throw new Error(`MapLibre style file is not valid JSON: ${stylePath}\n${error.message}`);
  }

  const validationErrors = validateStyleMin(style);

  if (validationErrors.length > 0) {
    const messages = validationErrors.map((error) => error.message).join("\n");
    throw new Error(`MapLibre style file is invalid: ${stylePath}\n${messages}`);
  }
}

async function updateStyleStatus(reason = "startup") {
  try {
    await validateStyleFile();
    styleStatus = {
      ok: true,
      path: stylePath,
      updatedAt: new Date().toISOString(),
      reason,
      error: null,
    };
    console.log(`[style] ok (${reason}): ${stylePath}`);
  } catch (error) {
    styleStatus = {
      ok: false,
      path: stylePath,
      updatedAt: new Date().toISOString(),
      reason,
      error: error.message,
    };
    console.error(`[style] error (${reason}): ${error.message}`);
  }

  broadcastStyleStatus();
  return styleStatus;
}

function broadcastStyleStatus() {
  const payload = `data: ${JSON.stringify(styleStatus)}\n\n`;

  for (const client of eventClients) {
    client.write(payload);
  }
}

function sendEvents(req, res) {
  res.writeHead(200, {
    "content-type": "text/event-stream; charset=utf-8",
    "cache-control": "no-store",
    connection: "keep-alive",
  });
  res.write(`data: ${JSON.stringify(styleStatus)}\n\n`);
  eventClients.add(res);

  req.on("close", () => {
    eventClients.delete(res);
  });
}

function watchStyleFile() {
  const styleDir = path.dirname(stylePath);
  const styleFile = path.basename(stylePath);

  watch(styleDir, (eventType, fileName) => {
    if (fileName && fileName !== styleFile) {
      return;
    }

    clearTimeout(validateTimer);
    validateTimer = setTimeout(() => {
      updateStyleStatus(eventType);
    }, 100);
  });
}

const server = createServer(async (req, res) => {
  try {
    const requestUrl = new URL(req.url || "/", `http://${req.headers.host}`);

    if (requestUrl.pathname === "/" || requestUrl.pathname === "/index.html") {
      await sendStatic(res, "index.html");
      return;
    }

    if (requestUrl.pathname === "/app.js") {
      await sendStatic(res, "app.js");
      return;
    }

    if (requestUrl.pathname === "/styles.css") {
      await sendStatic(res, "styles.css");
      return;
    }

    if (requestUrl.pathname === "/vendor/maplibre-gl.css") {
      await sendVendor(res, "maplibre-gl.css");
      return;
    }

    if (requestUrl.pathname === "/vendor/maplibre-gl.js") {
      await sendVendor(res, "maplibre-gl.js");
      return;
    }

    if (requestUrl.pathname === "/vendor/pmtiles.js") {
      await sendVendor(res, "pmtiles.js");
      return;
    }

    if (requestUrl.pathname === "/style.json") {
      await sendStyle(res);
      return;
    }

    if (requestUrl.pathname === "/style-status.json") {
      sendJson(res, styleStatus.ok ? 200 : 422, styleStatus);
      return;
    }

    if (requestUrl.pathname === "/local-sources.json") {
      await sendLocalSources(res);
      return;
    }

    if (requestUrl.pathname === "/events") {
      sendEvents(req, res);
      return;
    }

    sendText(res, 404, "Not found");
  } catch (error) {
    console.error(error);
    sendText(res, 500, "Internal server error");
  }
});

try {
  const status = await updateStyleStatus();

  if (!status.ok) {
    process.exit(1);
  }

  watchStyleFile();

  server.listen(port, () => {
    console.log(`MapLibre style preview: http://localhost:${port}`);
    console.log(`Style: ${stylePath}`);
  });
} catch (error) {
  console.error(error.message);
  process.exit(1);
}
