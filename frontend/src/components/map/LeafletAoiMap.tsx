"use client";

import { useEffect, useRef, useState, useCallback } from "react";
import L from "leaflet";
import {
  Lock,
  Unlock,
  Crosshair,
  Layers,
  Move,
  Pentagon,
  RotateCcw,
  Navigation,
  MapPin,
} from "lucide-react";
import { cn } from "@/lib/utils";

// Ensure Leaflet default icons work cleanly in Next.js bundle
delete (L.Icon.Default.prototype as any)._getIconUrl;
L.Icon.Default.mergeOptions({
  iconRetinaUrl: "https://unpkg.com/leaflet@1.9.4/dist/images/marker-icon-2x.png",
  iconUrl: "https://unpkg.com/leaflet@1.9.4/dist/images/marker-icon.png",
  shadowUrl: "https://unpkg.com/leaflet@1.9.4/dist/images/marker-shadow.png",
});

export interface AoiData {
  coordinates: [number, number][]; // [[lat, lng], ...]
  centroid: { lat: number; lng: number };
  formattedLocation: string; // "34.2345° N, 77.5612° E"
  areaKm2: number;
  isLocked: boolean;
  bounds?: [[number, number], [number, number]];
  regionName?: string;
}

export interface PresetLocation {
  id: string;
  name: string;
  lat: number;
  lng: number;
  zoom: number;
  defaultPolygon: [number, number][];
}

export const PRESET_REGIONS: PresetLocation[] = [
  {
    id: "ladakh",
    name: "Ladakh Ridge",
    lat: 34.2345,
    lng: 77.5612,
    zoom: 13,
    defaultPolygon: [
      [34.246, 77.545],
      [34.251, 77.575],
      [34.238, 77.592],
      [34.221, 77.578],
      [34.217, 77.548],
    ],
  },
  {
    id: "siachen",
    name: "Siachen Glacier",
    lat: 35.4211,
    lng: 77.1089,
    zoom: 12,
    defaultPolygon: [
      [35.45, 77.08],
      [35.445, 77.14],
      [35.395, 77.135],
      [35.4, 77.075],
    ],
  },
  {
    id: "arunachal",
    name: "Arunachal Tawang",
    lat: 27.5861,
    lng: 91.8594,
    zoom: 13,
    defaultPolygon: [
      [27.598, 91.842],
      [27.602, 91.875],
      [27.574, 91.88],
      [27.57, 91.848],
    ],
  },
  {
    id: "pangong",
    name: "Pangong Tso",
    lat: 33.7595,
    lng: 78.6674,
    zoom: 12,
    defaultPolygon: [
      [33.78, 78.63],
      [33.785, 78.71],
      [33.735, 78.705],
      [33.738, 78.625],
    ],
  },
  {
    id: "thar",
    name: "Thar Desert",
    lat: 27.0238,
    lng: 71.7533,
    zoom: 13,
    defaultPolygon: [
      [27.045, 71.73],
      [27.048, 71.775],
      [27.008, 71.78],
      [27.005, 71.735],
    ],
  },
];

export function formatCoordinateString(lat: number, lng: number): string {
  const latStr = `${Math.abs(lat).toFixed(4)}° ${lat >= 0 ? "N" : "S"}`;
  const lngStr = `${Math.abs(lng).toFixed(4)}° ${lng >= 0 ? "E" : "W"}`;
  return `${latStr}, ${lngStr}`;
}

export function calculatePolygonAreaKm2(coords: [number, number][]): number {
  if (coords.length < 3) return 0;
  const R = 6371;
  const avgLat = (coords.reduce((sum, c) => sum + c[0], 0) / coords.length) * (Math.PI / 180);
  const cosAvgLat = Math.cos(avgLat);

  const points = coords.map(([lat, lng]) => ({
    x: lng * (Math.PI / 180) * R * cosAvgLat,
    y: lat * (Math.PI / 180) * R,
  }));

  let area = 0;
  for (let i = 0; i < points.length; i++) {
    const j = (i + 1) % points.length;
    area += points[i].x * points[j].y;
    area -= points[j].x * points[i].y;
  }
  return Math.abs(area) / 2;
}

export function getCentroid(coords: [number, number][]): { lat: number; lng: number } {
  if (coords.length === 0) return { lat: 34.2345, lng: 77.5612 };
  const lat = coords.reduce((sum, c) => sum + c[0], 0) / coords.length;
  const lng = coords.reduce((sum, c) => sum + c[1], 0) / coords.length;
  return { lat, lng };
}

interface LeafletAoiMapProps {
  className?: string;
  onAoiChange?: (aoi: AoiData) => void;
  initialPreset?: string;
  initialCoordinates?: [number, number][];
}

export function LeafletAoiMap({
  className,
  onAoiChange,
  initialPreset = "ladakh",
  initialCoordinates,
}: LeafletAoiMapProps) {
  const containerRef = useRef<HTMLDivElement>(null);
  const mapRef = useRef<L.Map | null>(null);
  const polygonLayerRef = useRef<L.Polygon | null>(null);
  const vertexMarkersRef = useRef<L.Marker[]>([]);
  const baseLayersRef = useRef<{ [key: string]: L.TileLayer }>({});

  const seedCoords: [number, number][] = (() => {
    if (initialCoordinates && initialCoordinates.length >= 3) return initialCoordinates;
    const p = PRESET_REGIONS.find((r) => r.id === initialPreset) || PRESET_REGIONS[0];
    return p.defaultPolygon;
  })();

  const coordsRef = useRef<[number, number][]>(seedCoords);
  const onAoiChangeRef = useRef(onAoiChange);
  onAoiChangeRef.current = onAoiChange;

  const [activePreset, setActivePreset] = useState(initialPreset);
  const [mapType, setMapType] = useState<"satellite" | "hybrid" | "street">("satellite");
  const [isLocked, setIsLocked] = useState(true);
  const [aoiSelected, setAoiSelected] = useState(false);
  const [activeTool, setActiveTool] = useState<"edit" | "move-aoi" | "lock-center" | "polygon">("edit");
  const [mouseCoord, setMouseCoord] = useState<string>("34.2345° N, 77.5612° E");
  const [customPoints, setCustomPoints] = useState<[number, number][]>([]);
  const [currentAoi, setCurrentAoi] = useState<AoiData>(() => {
    const p = PRESET_REGIONS.find((r) => r.id === initialPreset) || PRESET_REGIONS[0];
    const area = calculatePolygonAreaKm2(seedCoords);
    const centroid = getCentroid(seedCoords);
    return {
      coordinates: seedCoords,
      centroid,
      formattedLocation: formatCoordinateString(centroid.lat, centroid.lng),
      areaKm2: Number(area.toFixed(2)),
      isLocked: true,
      regionName: p.name,
    };
  });

  const aoiSelectedRef = useRef(aoiSelected);
  aoiSelectedRef.current = aoiSelected;
  const activeToolRef = useRef(activeTool);
  activeToolRef.current = activeTool;
  const regionNameRef = useRef<string>(currentAoi.regionName || "Custom AOI");
  regionNameRef.current = currentAoi.regionName || "Custom AOI";

  // Helper to build AoiData snapshot without recreating callbacks unnecessarily
  const buildSnapshot = useCallback((coords: [number, number][], locked: boolean, regionName?: string): AoiData => {
    const area = calculatePolygonAreaKm2(coords);
    const centroid = getCentroid(coords);
    return {
      coordinates: coords,
      centroid,
      formattedLocation: formatCoordinateString(centroid.lat, centroid.lng),
      areaKm2: Number(area.toFixed(2)),
      isLocked: locked,
      regionName: regionName || regionNameRef.current,
    };
  }, []);

  // Live lightweight update during drag (updates polygon & stats without destroying marker handles mid-drag)
  const syncLiveUiState = useCallback((coords: [number, number][], regionName?: string) => {
    coordsRef.current = coords;
    const snap = buildSnapshot(coords, true, regionName);
    setCurrentAoi(snap);
    setIsLocked(true);
    onAoiChangeRef.current?.(snap);
  }, [buildSnapshot]);

  // Render polygon + draggable vertex markers + whole-AOI move drag handler
  const renderPolygonOnMap = useCallback(
    (coords: [number, number][], locked: boolean, selectedForMove: boolean) => {
      const map = mapRef.current;
      if (!map) return;

      if (polygonLayerRef.current) {
        polygonLayerRef.current.remove();
        polygonLayerRef.current = null;
      }
      vertexMarkersRef.current.forEach((m) => m.remove());
      vertexMarkersRef.current = [];

      if (coords.length < 3) return;

      const poly = L.polygon(coords, {
        color: selectedForMove ? "#0F8C7F" : "#D6532B",
        weight: selectedForMove ? 3 : locked ? 2.5 : 1.5,
        opacity: 0.95,
        fillColor: selectedForMove ? "#0F8C7F" : "#D6532B",
        fillOpacity: selectedForMove ? 0.36 : locked ? 0.3 : 0.16,
        dashArray: selectedForMove ? "6, 4" : locked ? undefined : "4, 4",
        interactive: true,
      }).addTo(map);

      // Visual cursor feedback on the polygon element
      const polyEl = poly.getElement() as HTMLElement | undefined;
      if (polyEl) {
        polyEl.style.cursor = selectedForMove ? "move" : "pointer";
      }

      // Click polygon to select / toggle whole-AOI move mode; drag directly to translate entire AOI
      let isDraggingWhole = false;
      let dragStartLatLng: L.LatLng | null = null;
      let dragStartCoords: [number, number][] = [];
      let didMoveDuringDrag = false;

      const onDocOrMapMove = (ev: L.LeafletMouseEvent) => {
        if (!isDraggingWhole || !dragStartLatLng) return;
        const dLat = ev.latlng.lat - dragStartLatLng.lat;
        const dLng = ev.latlng.lng - dragStartLatLng.lng;
        if (Math.abs(dLat) > 1e-6 || Math.abs(dLng) > 1e-6) {
          didMoveDuringDrag = true;
        }
        const shifted: [number, number][] = dragStartCoords.map(([la, ln]) => [la + dLat, ln + dLng]);
        poly.setLatLngs(shifted);
        shifted.forEach((pt, idx) => {
          vertexMarkersRef.current[idx]?.setLatLng(pt);
        });
        syncLiveUiState(shifted, regionNameRef.current);
      };

      const finishWholeDrag = () => {
        if (!isDraggingWhole) return;
        isDraggingWhole = false;
        map.off("mousemove", onDocOrMapMove);
        map.off("mouseup", finishWholeDrag);
        map.dragging.enable();
        if (didMoveDuringDrag) {
          const finalSnap = buildSnapshot(coordsRef.current, true, regionNameRef.current);
          setCurrentAoi(finalSnap);
          onAoiChangeRef.current?.(finalSnap);
        }
      };

      poly.on("mousedown", (e: L.LeafletMouseEvent) => {
        if (activeToolRef.current === "polygon" && !locked) return;
        L.DomEvent.stopPropagation(e);
        // Either clicking enters move-selected mode OR if already selected/move tool, drag translates whole polygon!
        if (!aoiSelectedRef.current && activeToolRef.current !== "move-aoi") {
          setAoiSelected(true);
          setActiveTool("move-aoi");
          aoiSelectedRef.current = true;
        }
        isDraggingWhole = true;
        didMoveDuringDrag = false;
        dragStartLatLng = e.latlng;
        dragStartCoords = coordsRef.current.map(([a, b]) => [a, b]);
        map.dragging.disable();
        map.on("mousemove", onDocOrMapMove);
        map.on("mouseup", finishWholeDrag);
      });

      polygonLayerRef.current = poly;

      // Render truly draggable Leaflet markers for every vertex
      coords.forEach(([lat, lng], idx) => {
        const icon = L.divIcon({
          className: "aoi-vertex-handle",
          html: `<div title="Drag point ${idx + 1} to reshape (right-click to remove)" style="width:14px;height:14px;border-radius:9999px;background:#ffffff;border:2.5px solid ${selectedForMove ? "#0F8C7F" : "#D6532B"};box-shadow:0 1px 4px rgba(0,0,0,0.45);cursor:grab;"></div>`,
          iconSize: [14, 14],
          iconAnchor: [7, 7],
        });

        const marker = L.marker([lat, lng], {
          icon,
          draggable: true,
          zIndexOffset: 500,
        }).addTo(map);

        marker.on("drag", () => {
          const pos = marker.getLatLng();
          const updated: [number, number][] = coordsRef.current.map((pt, i) =>
            i === idx ? [pos.lat, pos.lng] : pt
          );
          poly.setLatLngs(updated);
          syncLiveUiState(updated, regionNameRef.current);
        });

        marker.on("dragend", () => {
          const pos = marker.getLatLng();
          const updated: [number, number][] = coordsRef.current.map((pt, i) =>
            i === idx ? [pos.lat, pos.lng] : pt
          );
          const snap = buildSnapshot(updated, true, regionNameRef.current);
          coordsRef.current = updated;
          setCurrentAoi(snap);
          onAoiChangeRef.current?.(snap);
        });

        marker.on("contextmenu", (e: L.LeafletMouseEvent) => {
          L.DomEvent.stopPropagation(e);
          if (coordsRef.current.length <= 3) return;
          const filtered = coordsRef.current.filter((_, i) => i !== idx);
          coordsRef.current = filtered;
          const snap = buildSnapshot(filtered, true, regionNameRef.current);
          setCurrentAoi(snap);
          onAoiChangeRef.current?.(snap);
          renderPolygonOnMap(filtered, true, aoiSelectedRef.current);
        });

        vertexMarkersRef.current.push(marker);
      });
    },
    [buildSnapshot, syncLiveUiState]
  );

  // Full commit helper (updates state + redraws handles cleanly)
  const commitAoi = useCallback(
    (coords: [number, number][], locked: boolean, regionName?: string, selected = aoiSelectedRef.current) => {
      coordsRef.current = coords;
      const data = buildSnapshot(coords, locked, regionName);
      setCurrentAoi(data);
      setIsLocked(locked);
      renderPolygonOnMap(coords, locked, selected);
      onAoiChangeRef.current?.(data);
    },
    [buildSnapshot, renderPolygonOnMap]
  );

  // Sync style when Move AOI selection toggles
  useEffect(() => {
    if (mapRef.current && coordsRef.current.length >= 3 && isLocked) {
      renderPolygonOnMap(coordsRef.current, true, aoiSelected);
    }
  }, [aoiSelected, isLocked, renderPolygonOnMap]);

  // Initialize Map once
  useEffect(() => {
    if (!containerRef.current || mapRef.current) return;

    const initialCentroid = getCentroid(coordsRef.current);
    const preset = PRESET_REGIONS.find((p) => p.id === initialPreset) || PRESET_REGIONS[0];

    const map = L.map(containerRef.current, {
      center: [initialCentroid.lat || preset.lat, initialCentroid.lng || preset.lng],
      zoom: preset.zoom,
      minZoom: 3,
      maxZoom: 18,
      zoomControl: false,
      attributionControl: false,
      scrollWheelZoom: true,
      dragging: true,
      touchZoom: true,
      tapHold: false,
      bounceAtZoomLimits: false,
    });

    mapRef.current = map;

    const container = containerRef.current;
    L.DomEvent.disableScrollPropagation(container);
    L.DomEvent.disableClickPropagation(container);

    const handleTouchStart = (e: TouchEvent) => {
      const target = e.target as HTMLElement | null;
      if (target?.closest("button") || target?.closest("input") || target?.closest("select")) return;
      e.stopPropagation();
    };
    const handleTouchMove = (e: TouchEvent) => {
      const target = e.target as HTMLElement | null;
      if (target?.closest("button") || target?.closest("input") || target?.closest("select")) return;
      if (e.cancelable) e.preventDefault();
      e.stopPropagation();
    };
    const handleWheel = (e: WheelEvent) => {
      e.stopPropagation();
    };

    container.addEventListener("touchstart", handleTouchStart, { passive: true });
    container.addEventListener("touchmove", handleTouchMove, { passive: false });
    container.addEventListener("wheel", handleWheel, { passive: true });

    const satLayer = L.tileLayer(
      "https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{z}/{y}/{x}",
      { maxZoom: 19, attribution: "Esri World Imagery" }
    );
    const labelLayer = L.tileLayer(
      "https://server.arcgisonline.com/ArcGIS/rest/services/Reference/World_Boundaries_and_Places/MapServer/tile/{z}/{y}/{x}",
      { maxZoom: 19 }
    );
    const streetLayer = L.tileLayer(
      "https://{s}.basemaps.cartocdn.com/rastertiles/voyager/{z}/{x}/{y}{r}.png",
      { maxZoom: 19, attribution: "CartoDB Voyager" }
    );

    baseLayersRef.current = {
      satellite: satLayer,
      hybrid: L.layerGroup([satLayer, labelLayer]) as any,
      street: streetLayer,
    };

    satLayer.addTo(map);

    map.on("mousemove", (e) => {
      setMouseCoord(formatCoordinateString(e.latlng.lat, e.latlng.lng));
    });

    // Click empty background to deselect whole-AOI move mode (unless drawing custom polygon)
    map.on("click", () => {
      if (activeToolRef.current !== "polygon" && aoiSelectedRef.current) {
        setAoiSelected(false);
        setActiveTool("edit");
      }
    });

    renderPolygonOnMap(coordsRef.current, true, false);

    return () => {
      container.removeEventListener("touchstart", handleTouchStart);
      container.removeEventListener("touchmove", handleTouchMove);
      container.removeEventListener("wheel", handleWheel);
      map.remove();
      mapRef.current = null;
    };
  }, [initialPreset, renderPolygonOnMap]);

  // Handle map type switch
  useEffect(() => {
    if (!mapRef.current) return;
    const map = mapRef.current;
    Object.values(baseLayersRef.current).forEach((l) => {
      if (map.hasLayer(l)) map.removeLayer(l);
    });
    const active = baseLayersRef.current[mapType];
    if (active) active.addTo(map);
  }, [mapType]);

  // Lock visible display center viewport as AOI
  const lockCurrentDisplay = useCallback(() => {
    if (!mapRef.current) return;
    const map = mapRef.current;
    const bounds = map.getBounds();

    const north = bounds.getNorth();
    const south = bounds.getSouth();
    const east = bounds.getEast();
    const west = bounds.getWest();

    const padLat = (north - south) * 0.2;
    const padLng = (east - west) * 0.2;

    const boxPolygon: [number, number][] = [
      [north - padLat, west + padLng],
      [north - padLat, east - padLng],
      [south + padLat, east - padLng],
      [south + padLat, west + padLng],
    ];

    setAoiSelected(false);
    setActiveTool("edit");
    commitAoi(boxPolygon, true, "Display Focused Area", false);
  }, [commitAoi]);

  const handleSelectPreset = (presetId: string) => {
    const p = PRESET_REGIONS.find((r) => r.id === presetId);
    if (!p || !mapRef.current) return;
    setActivePreset(presetId);
    setAoiSelected(false);
    setActiveTool("edit");
    mapRef.current.flyTo([p.lat, p.lng], p.zoom, { duration: 1.0 });
    commitAoi(p.defaultPolygon, true, p.name, false);
  };

  const handleGeolocate = () => {
    if (!navigator.geolocation || !mapRef.current) return;
    navigator.geolocation.getCurrentPosition((pos) => {
      const { latitude, longitude } = pos.coords;
      if (mapRef.current) {
        mapRef.current.flyTo([latitude, longitude], 14, { duration: 1.2 });
        const span = 0.012;
        const poly: [number, number][] = [
          [latitude + span, longitude - span],
          [latitude + span, longitude + span],
          [latitude - span, longitude + span],
          [latitude - span, longitude - span],
        ];
        setAoiSelected(false);
        setActiveTool("edit");
        commitAoi(poly, true, "Local Geolocation AOI", false);
      }
    });
  };

  // Custom polygon click-to-draw points mode
  useEffect(() => {
    if (!mapRef.current) return;
    const map = mapRef.current;

    const handleMapClick = (e: L.LeafletMouseEvent) => {
      if (isLocked || activeTool !== "polygon") return;
      const newPt: [number, number] = [e.latlng.lat, e.latlng.lng];
      const next = [...customPoints, newPt];
      setCustomPoints(next);
      coordsRef.current = next;
      if (next.length >= 3) {
        renderPolygonOnMap(next, false, false);
      } else {
        vertexMarkersRef.current.forEach((m) => m.remove());
        vertexMarkersRef.current = next.map(([la, ln]) => {
          const icon = L.divIcon({
            className: "aoi-vertex-handle",
            html: `<div style="width:12px;height:12px;border-radius:9999px;background:#ffffff;border:2.5px solid #D6532B;"></div>`,
            iconSize: [12, 12],
            iconAnchor: [6, 6],
          });
          return L.marker([la, ln], { icon }).addTo(map);
        });
      }
    };

    map.on("click", handleMapClick);
    return () => {
      map.off("click", handleMapClick);
    };
  }, [isLocked, activeTool, customPoints, renderPolygonOnMap]);

  return (
    <div
      className={cn(
        "relative overflow-hidden rounded-xl border border-line bg-[#1c221d] touch-none select-none aoi-map-viewport",
        className
      )}
    >
      {/* Real Leaflet Map Container */}
      <div
        ref={containerRef}
        className={cn(
          "absolute inset-0 h-full w-full z-0 touch-none select-none",
          activeTool === "polygon" && !isLocked ? "cursor-crosshair" : "cursor-grab active:cursor-grabbing"
        )}
      />

      {/* Reticle guide when unlocked in lock-center mode */}
      {!isLocked && activeTool === "lock-center" && (
        <div className="absolute inset-0 pointer-events-none flex items-center justify-center z-10">
          <div className="w-[60%] h-[60%] border-2 border-dashed border-primary/80 rounded-lg bg-primary/10 flex items-center justify-center relative">
            <Crosshair className="text-primary size-6 animate-pulse" />
            <span className="absolute bottom-2 text-[10px] font-semibold tracking-wider uppercase text-white bg-black/70 px-2 py-0.5 rounded shadow">
              AOI Target Frame
            </span>
          </div>
        </div>
      )}

      {/* Top Bar: Preset Pills + Map Layers */}
      <div className="absolute top-2 left-2 right-2 z-20 flex items-center justify-between gap-1.5 pointer-events-none">
        <div className="flex items-center gap-1 overflow-x-auto no-scrollbar pointer-events-auto bg-surface/90 backdrop-blur-md p-1 rounded-lg border border-line-strong shadow-sm max-w-[calc(100%-88px)]">
          <span className="text-[10px] font-bold text-muted px-1.5 uppercase tracking-wider shrink-0 flex items-center gap-1">
            <MapPin size={11} className="text-primary" /> AOI:
          </span>
          {PRESET_REGIONS.map((preset) => {
            const active = activePreset === preset.id;
            return (
              <button
                key={preset.id}
                type="button"
                onClick={() => handleSelectPreset(preset.id)}
                className={cn(
                  "px-2 py-0.5 rounded text-[11px] font-medium whitespace-nowrap transition-all",
                  active
                    ? "bg-primary text-white shadow-xs"
                    : "text-ink-soft hover:bg-canvas hover:text-ink"
                )}
              >
                {preset.name}
              </button>
            );
          })}
        </div>

        <div className="flex items-center gap-1 pointer-events-auto bg-surface/90 backdrop-blur-md p-1 rounded-lg border border-line-strong shadow-sm shrink-0">
          <button
            type="button"
            title="Toggle Satellite / Hybrid / Street"
            onClick={() => {
              setMapType((curr) => (curr === "satellite" ? "hybrid" : curr === "hybrid" ? "street" : "satellite"));
            }}
            className="p-1 rounded hover:bg-canvas text-ink-soft hover:text-ink transition flex items-center gap-1 text-[11px] font-medium px-1.5"
          >
            <Layers size={13} className="text-teal" />
            <span className="hidden sm:inline capitalize">{mapType}</span>
          </button>
          <button
            type="button"
            title="Locate my position"
            onClick={handleGeolocate}
            className="p-1 rounded hover:bg-canvas text-ink-soft hover:text-ink transition"
          >
            <Navigation size={13} />
          </button>
        </div>
      </div>

      {/* Floating Left Tools: Zoom + Move Whole AOI + Draw Polygon + Re-center Lock */}
      <div className="absolute bottom-11 left-2 z-20 flex flex-col gap-1 pointer-events-auto bg-surface/90 backdrop-blur-md p-1 rounded-lg border border-line-strong shadow-sm">
        <button
          type="button"
          onClick={() => mapRef.current?.zoomIn()}
          className="h-6 w-6 rounded hover:bg-canvas grid place-items-center text-ink text-xs font-bold"
          title="Zoom In"
        >
          +
        </button>
        <button
          type="button"
          onClick={() => mapRef.current?.zoomOut()}
          className="h-6 w-6 rounded hover:bg-canvas grid place-items-center text-ink text-xs font-bold"
          title="Zoom Out"
        >
          -
        </button>
        <div className="h-px bg-line my-0.5" />
        <button
          type="button"
          onClick={() => {
            const next = !aoiSelected;
            setAoiSelected(next);
            setIsLocked(true);
            setActiveTool(next ? "move-aoi" : "edit");
          }}
          className={cn(
            "h-6 w-6 rounded grid place-items-center transition",
            aoiSelected || activeTool === "move-aoi"
              ? "bg-teal text-white shadow-xs"
              : "text-ink-soft hover:bg-canvas hover:text-ink"
          )}
          title={aoiSelected ? "Whole AOI selected — drag orange polygon anywhere to move" : "Select whole AOI polygon to move"}
        >
          <Move size={12} />
        </button>
        <button
          type="button"
          onClick={() => {
            setAoiSelected(false);
            setIsLocked(false);
            setActiveTool("polygon");
            setCustomPoints([]);
            vertexMarkersRef.current.forEach((m) => m.remove());
            vertexMarkersRef.current = [];
            polygonLayerRef.current?.remove();
            polygonLayerRef.current = null;
          }}
          className={cn(
            "h-6 w-6 rounded grid place-items-center transition",
            activeTool === "polygon" && !isLocked
              ? "bg-primary text-white shadow-xs"
              : "text-ink-soft hover:bg-canvas hover:text-ink"
          )}
          title="Draw custom polygon vertices on map"
        >
          <Pentagon size={12} />
        </button>
        <button
          type="button"
          onClick={() => {
            if (isLocked) {
              setAoiSelected(false);
              setIsLocked(false);
              setActiveTool("lock-center");
            } else {
              lockCurrentDisplay();
            }
          }}
          className={cn(
            "h-6 w-6 rounded grid place-items-center transition",
            isLocked && activeTool !== "polygon" ? "text-primary hover:bg-canvas" : "bg-primary text-white"
          )}
          title={isLocked ? "Unlock to aim display frame" : "Lock Center Viewport as AOI"}
        >
          {isLocked ? <Unlock size={12} /> : <Lock size={12} />}
        </button>
        <button
          type="button"
          onClick={() => handleSelectPreset(activePreset)}
          className="h-6 w-6 rounded grid place-items-center text-ink-soft hover:bg-canvas hover:text-ink transition"
          title="Reset AOI polygon to preset default"
        >
          <RotateCcw size={12} />
        </button>
      </div>

      {/* Bottom Interactive Guide & Action Bar */}
      <div className="absolute bottom-2 left-2 right-2 z-20 flex flex-wrap items-center justify-between gap-1.5 pointer-events-none">
        <div className="flex items-center gap-1.5 bg-black/80 backdrop-blur-md px-2.5 py-1 rounded-lg text-white text-[11px] font-medium border border-white/10 pointer-events-auto shadow-md">
          {!isLocked ? (
            <>
              <span className="h-2 w-2 rounded-full bg-amber-400 animate-ping shrink-0" />
              <span className="text-amber-300 font-semibold">
                {activeTool === "polygon" ? `DRAWING (${customPoints.length} pts)` : "ADJUSTING"}
              </span>
              <span className="text-white/75 text-[10.5px]">
                {activeTool === "polygon" ? "Click 3+ points on map" : "Pan/Zoom to aim"}
              </span>
            </>
          ) : aoiSelected ? (
            <>
              <span className="h-2 w-2 rounded-full bg-teal-400 animate-pulse shrink-0" />
              <span className="font-semibold text-teal-300">AOI SELECTED</span>
              <span className="text-white/40">|</span>
              <span>Drag shaded region to move · {currentAoi.areaKm2} km²</span>
            </>
          ) : (
            <>
              <span className="h-2 w-2 rounded-full bg-emerald-400 animate-pulse shrink-0" />
              <span className="font-semibold text-emerald-300">LOCKED</span>
              <span className="text-white/40">|</span>
              <span className="font-semibold">{currentAoi.areaKm2} km²</span>
              <span className="hidden sm:inline text-white/70 font-mono text-[10px]">
                ({mouseCoord})
              </span>
            </>
          )}
        </div>

        <div className="pointer-events-auto flex items-center gap-1.5">
          {!isLocked ? (
            <button
              type="button"
              onClick={() => {
                if (activeTool === "polygon" && customPoints.length >= 3) {
                  setActiveTool("edit");
                  commitAoi(customPoints, true, "Custom Drawn AOI", false);
                } else {
                  lockCurrentDisplay();
                }
              }}
              className="inline-flex items-center gap-1 h-7 px-2.5 rounded-lg bg-primary hover:bg-primary-hover text-white text-[11.5px] font-semibold shadow-md transition"
            >
              <Lock size={12} /> {activeTool === "polygon" ? "Finish Polygon" : "Lock Display AOI"}
            </button>
          ) : (
            <>
              <button
                type="button"
                onClick={() => {
                  const next = !aoiSelected;
                  setAoiSelected(next);
                  setActiveTool(next ? "move-aoi" : "edit");
                }}
                className={cn(
                  "inline-flex items-center gap-1 h-7 px-2.5 rounded-lg text-[11.5px] font-medium border shadow-md transition",
                  aoiSelected
                    ? "bg-teal text-white border-teal"
                    : "bg-surface/95 hover:bg-canvas text-ink border-line-strong"
                )}
              >
                <Move size={12} /> {aoiSelected ? "Done Moving" : "Move AOI"}
              </button>
              <button
                type="button"
                onClick={() => {
                  setAoiSelected(false);
                  setIsLocked(false);
                  setActiveTool("lock-center");
                }}
                className="inline-flex items-center gap-1 h-7 px-2.5 rounded-lg bg-surface/95 hover:bg-canvas text-ink text-[11.5px] font-medium border border-line-strong shadow-md transition"
              >
                <Unlock size={12} /> Re-center
              </button>
            </>
          )}
        </div>
      </div>
    </div>
  );
}
