// The one place that talks to MapLibre. Pages describe what to draw as plain data.
import type { FeatureCollection, Geometry } from "geojson";
import maplibregl from "maplibre-gl";
import type { GeoJSONSource, StyleSpecification } from "maplibre-gl";
import "maplibre-gl/dist/maplibre-gl.css";
import { useEffect, useRef, useState } from "react";

import { toPosition } from "../lib/geo";
import type { Coordinate } from "../types/common";

export interface MapMarker {
  id: string;
  at: Coordinate;
  /** One or two characters inside the marker; the legend explains them. */
  symbol: string;
  color: string;
  title: string;
  /** Diameter in pixels. */
  size?: number;
  onSelect?: () => void;
  selected?: boolean;
}

/** Many small points, drawn by the GPU instead of one element each. */
export interface MapDot {
  id: string;
  at: Coordinate;
  color: string;
  selected?: boolean;
}

export interface MapLine {
  id: string;
  coordinates: [number, number][];
  color: string;
  dashed?: boolean;
}

export interface MapArea {
  id: string;
  geometry: Geometry;
  color: string;
}

export interface LegendItem {
  symbol: string;
  color: string;
  text: string;
  shape?: "marker" | "dot" | "line" | "dashed" | "area";
}

interface MapViewProps {
  label: string;
  markers?: MapMarker[];
  dots?: MapDot[];
  lines?: MapLine[];
  areas?: MapArea[];
  legend?: LegendItem[];
  /** The view moves to these points when they change, not when anything else does. */
  fitTo: Coordinate[];
  onDotSelect?: (id: string) => void;
  onMapClick?: (at: Coordinate) => void;
  className?: string;
}

const STYLE_URL = import.meta.env.VITE_MAP_STYLE_URL || "https://tiles.openfreemap.org/styles/positron";
const STYLE_TIMEOUT_MS = 8000;
const SAN_FRANCISCO: [number, number] = [-122.4376, 37.7689];

const PLAIN_STYLE: StyleSpecification = {
  version: 8,
  sources: {},
  layers: [{ id: "background", type: "background", paint: { "background-color": "#eceef0" } }],
};

/** The background map comes from a public server. Without it, our own data is still drawn. */
async function loadStyle(): Promise<{ style: StyleSpecification; plain: boolean }> {
  try {
    const response = await fetch(STYLE_URL, { signal: AbortSignal.timeout(STYLE_TIMEOUT_MS) });
    if (!response.ok) throw new Error(`Map style answered ${response.status}`);
    return { style: (await response.json()) as StyleSpecification, plain: false };
  } catch {
    return { style: PLAIN_STYLE, plain: true };
  }
}

const EMPTY: FeatureCollection = { type: "FeatureCollection", features: [] };

function addDataLayers(map: maplibregl.Map) {
  for (const source of ["areas", "lines", "dots"]) map.addSource(source, { type: "geojson", data: EMPTY });
  const color: ["get", string] = ["get", "color"];
  map.addLayer({ id: "areas-fill", type: "fill", source: "areas", paint: { "fill-color": color, "fill-opacity": 0.12 } });
  map.addLayer({ id: "areas-edge", type: "line", source: "areas", paint: { "line-color": color, "line-width": 1.5 } });
  const round = { "line-cap": "round", "line-join": "round" } as const;
  map.addLayer({ id: "lines-solid", type: "line", source: "lines", filter: ["!", ["get", "dashed"]], layout: round, paint: { "line-color": color, "line-width": 4 } });
  map.addLayer({ id: "lines-dashed", type: "line", source: "lines", filter: ["get", "dashed"], paint: { "line-color": color, "line-width": 2, "line-dasharray": [2, 2] } });
  map.addLayer({
    id: "dots",
    type: "circle",
    source: "dots",
    paint: {
      "circle-color": color,
      "circle-radius": ["case", ["get", "selected"], 9, 5.5],
      "circle-stroke-color": ["case", ["get", "selected"], "#191919", "#ffffff"],
      "circle-stroke-width": 2,
    },
  });
}

function markerElement(marker: MapMarker): HTMLElement {
  const element = document.createElement(marker.onSelect ? "button" : "div");
  const size = marker.size ?? 26;
  element.textContent = marker.symbol;
  element.title = marker.title;
  if (marker.onSelect) {
    element.setAttribute("type", "button");
    element.setAttribute("aria-pressed", String(marker.selected ?? false));
  } else element.setAttribute("role", "img");
  element.setAttribute("aria-label", marker.title);
  Object.assign(element.style, {
    width: `${size}px`,
    height: `${size}px`,
    borderRadius: "50%",
    background: marker.color,
    color: "#ffffff",
    border: "2px solid #ffffff",
    boxShadow: marker.selected ? "0 0 0 3px #191919" : "0 0 0 1px rgba(0,0,0,.35)",
    display: "grid",
    placeItems: "center",
    fontSize: "12px",
    fontWeight: "600",
    lineHeight: "1",
    padding: "0",
  });
  element.addEventListener("click", (event) => {
    event.stopPropagation();
    marker.onSelect?.();
  });
  return element;
}

export default function MapView({ label, markers = [], dots = [], lines = [], areas = [], legend = [], fitTo, onDotSelect, onMapClick, className = "h-96" }: MapViewProps) {
  const container = useRef<HTMLDivElement>(null);
  const [map, setMap] = useState<maplibregl.Map | null>(null);
  const [problem, setProblem] = useState<"no_basemap" | "no_webgl" | null>(null);
  // Counts sizes that spoiled a fit, so the view is fitted again for the real one.
  const [sizeFixes, setSizeFixes] = useState(0);
  // Handlers change on every render; the map's listeners are added once and read them here.
  const handlers = useRef({ onDotSelect, onMapClick });
  handlers.current = { onDotSelect, onMapClick };

  useEffect(() => {
    let cancelled = false;
    let created: maplibregl.Map | null = null;
    let sizeWatcher: ResizeObserver | null = null;
    void loadStyle().then(({ style, plain }) => {
      if (cancelled || !container.current) return;
      try {
        created = new maplibregl.Map({
          container: container.current,
          style,
          center: SAN_FRANCISCO,
          zoom: 11.5,
          attributionControl: { compact: true, customAttribution: plain ? "© OpenStreetMap contributors" : undefined },
        });
      } catch (error) {
        console.error("The map couldn't start", error);
        setProblem("no_webgl");
        return;
      }
      const instance = created;
      if (plain) setProblem("no_basemap");
      instance.addControl(new maplibregl.NavigationControl({ showCompass: false }), "top-right");
      instance.addControl(new maplibregl.ScaleControl({ unit: "metric" }), "bottom-right");
      // MapLibre handles later resizes itself but misses two cases: it ignores the first
      // resize event, so a map created before its container has a size stays at the 400 px
      // fallback; and a resize during the move to `fitTo` ends centred for the old size.
      let known = { width: container.current.clientWidth, height: container.current.clientHeight };
      sizeWatcher = new ResizeObserver(([entry]) => {
        const { width, height } = entry!.contentRect;
        if (width === known.width && height === known.height) return;
        const refit = known.width === 0 || known.height === 0 || instance.isMoving();
        known = { width, height };
        instance.resize();
        if (refit) setSizeFixes((count) => count + 1);
      });
      sizeWatcher.observe(container.current);
      instance.once("style.load", () => {
        addDataLayers(instance);
        setMap(instance);
      });
      instance.on("click", (event) => {
        const { onDotSelect: select, onMapClick: click } = handlers.current;
        if (select && instance.getLayer("dots")) {
          const { x, y } = event.point;
          const [hit] = instance.queryRenderedFeatures([[x - 4, y - 4], [x + 4, y + 4]], { layers: ["dots"] });
          if (hit) return select(String(hit.properties.id));
        }
        click?.({ lon: event.lngLat.lng, lat: event.lngLat.lat });
      });
      instance.on("mousemove", "dots", () => (instance.getCanvas().style.cursor = "pointer"));
      instance.on("mouseleave", "dots", () => (instance.getCanvas().style.cursor = ""));
    });
    return () => {
      cancelled = true;
      sizeWatcher?.disconnect();
      setMap(null);
      created?.remove();
    };
  }, []);

  // Serialized inputs, so parents don't have to memoize the arrays they build.
  const shapes = JSON.stringify({ dots, lines, areas });
  useEffect(() => {
    if (!map) return;
    const data = JSON.parse(shapes) as { dots: MapDot[]; lines: MapLine[]; areas: MapArea[] };
    const collection = (features: { geometry: Geometry; properties: Record<string, unknown> }[]): FeatureCollection => ({
      type: "FeatureCollection",
      features: features.map((feature) => ({ type: "Feature", ...feature })),
    });
    map.getSource<GeoJSONSource>("areas")?.setData(collection(data.areas.map(({ geometry, ...properties }) => ({ geometry, properties }))));
    map.getSource<GeoJSONSource>("lines")?.setData(
      collection(
        data.lines.map(({ coordinates, id, color, dashed = false }) => ({
          geometry: { type: "LineString", coordinates },
          properties: { id, color, dashed },
        })),
      ),
    );
    map.getSource<GeoJSONSource>("dots")?.setData(
      collection(
        data.dots.map(({ at, id, color, selected = false }) => ({
          geometry: { type: "Point", coordinates: toPosition(at) },
          properties: { id, color, selected },
        })),
      ),
    );
  }, [map, shapes]);

  const currentMarkers = useRef(markers);
  currentMarkers.current = markers;
  const markerKey = JSON.stringify(markers); // leaves out onSelect, which is read when clicked
  useEffect(() => {
    if (!map) return;
    const added = currentMarkers.current.map((marker) => {
      const live = marker.onSelect
        ? { ...marker, onSelect: () => currentMarkers.current.find((m) => m.id === marker.id)?.onSelect?.() }
        : marker;
      return new maplibregl.Marker({ element: markerElement(live) }).setLngLat(toPosition(marker.at)).addTo(map);
    });
    return () => added.forEach((marker) => marker.remove());
  }, [map, markerKey]);

  const fitKey = JSON.stringify(fitTo);
  useEffect(() => {
    const points = JSON.parse(fitKey) as Coordinate[];
    if (!map || points.length === 0) return;
    const bounds = new maplibregl.LngLatBounds();
    for (const point of points) bounds.extend(toPosition(point));
    const reduceMotion = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    map.fitBounds(bounds, { padding: 60, maxZoom: 17.5, duration: reduceMotion ? 0 : 500 });
  }, [map, fitKey, sizeFixes]);

  return (
    <div>
      <div className={`relative overflow-hidden bg-[#eceef0] ${className}`}>
        <div ref={container} className="map-canvas" role="region" aria-label={label} />
        {problem && (
          <p role="status" className="absolute left-2 top-2 max-w-64 rounded bg-surface px-2 py-1 text-xs shadow">
            {problem === "no_basemap"
              ? "The background map couldn't be loaded. Your data is still shown to scale."
              : "This browser can't draw the map, usually because WebGL is off. The rest of the page still works."}
          </p>
        )}
      </div>
      {legend.length > 0 && <Legend items={legend} />}
    </div>
  );
}

function Legend({ items }: { items: LegendItem[] }) {
  return (
    <ul aria-label="Map legend" className="flex flex-wrap gap-x-4 gap-y-1.5 border-t border-line px-4 py-2.5 text-xs text-muted">
      {items.map(({ shape = "marker", symbol, color, text }) => (
        <li key={text} className="flex items-center gap-1.5">
          {shape === "marker" && (
            <span aria-hidden className="grid size-4 place-items-center rounded-full text-[10px] font-semibold text-white" style={{ background: color }}>
              {symbol}
            </span>
          )}
          {shape === "dot" && <span aria-hidden className="size-2.5 rounded-full" style={{ background: color }} />}
          {(shape === "line" || shape === "dashed") && (
            <span aria-hidden className="w-5" style={{ borderTop: `${shape === "line" ? 4 : 2}px ${shape === "line" ? "solid" : "dashed"} ${color}` }} />
          )}
          {shape === "area" && <span aria-hidden className="size-3 rounded-sm border" style={{ borderColor: color, background: `${color}22` }} />}
          {text}
        </li>
      ))}
    </ul>
  );
}
