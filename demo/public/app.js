const emptyStyle = {
  version: 8,
  sources: {},
  layers: [
    {
      id: "background",
      type: "background",
      paint: {
        "background-color": "#e7e3d8",
      },
    },
  ],
};

const pmtilesProtocol = new pmtiles.Protocol();
maplibregl.addProtocol("pmtiles", pmtilesProtocol.tile);

let currentStatusUpdatedAt = null;

const map = new maplibregl.Map({
  container: "map",
  style: emptyStyle,
  hash: true,
});

map.addControl(new maplibregl.NavigationControl({ visualizePitch: true }), "top-right");
map.addControl(new maplibregl.ScaleControl({ unit: "metric" }), "bottom-left");

async function loadStyle(reason = "manual") {
  try {
    const response = await fetch(`/style.json?cache=${Date.now()}`, {
      cache: "no-store",
    });

    if (!response.ok) {
      const status = await response.json().catch(() => null);
      throw new Error(status?.error || `Style request failed with HTTP ${response.status}`);
    }

    const style = await response.json();
    map.setStyle(style, { diff: false });
    console.info(`[style] reloaded (${reason})`);
  } catch (error) {
    console.error("[style]", error);
  }
}

async function loadStatus() {
  try {
    const response = await fetch(`/style-status.json?cache=${Date.now()}`, {
      cache: "no-store",
    });
    const status = await response.json();

    if (!status.ok) {
      throw new Error(status.error || "Style is invalid");
    }

    currentStatusUpdatedAt = status.updatedAt;
    console.info("[style] watcher connected");
  } catch (error) {
    console.error("[style]", error);
  }
}

function connectEvents() {
  const events = new EventSource("/events");

  events.onmessage = (event) => {
    const status = JSON.parse(event.data);

    if (status.updatedAt === currentStatusUpdatedAt) {
      return;
    }

    currentStatusUpdatedAt = status.updatedAt;

    if (!status.ok) {
      console.error("[style]", status.error || "Style is invalid");
      return;
    }

    loadStyle(status.reason || "change");
  };

  events.onerror = () => {
    console.error("[style] watcher disconnected");
  };
}

map.on("error", (event) => {
  console.error("[maplibre]", event.error || "MapLibre rendering error");
});

await loadStatus();
await loadStyle("startup");
connectEvents();
