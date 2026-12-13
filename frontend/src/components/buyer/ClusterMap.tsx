// frontend/src/components/buyer/ClusterMap.tsx
import React, { useEffect, useState } from "react";
import { MapContainer, TileLayer, CircleMarker, Tooltip, useMap, useMapEvents } from "react-leaflet";
import "leaflet/dist/leaflet.css";
import { Cluster, ClusterStatus, formatINR } from "./types";
import { groupBy, km, Warehouse } from "./mapTools";

interface ClusterMapProps {
    clusters: Cluster[];
    selectedId?: string;
    onSelect: (id: string) => void;
    warehouse: Warehouse | null;
    placing: boolean;                                   // the next click on the map sets the warehouse
    onPlace: (lat: number, lon: number) => void;
}

const MARKER_COLORS: Record<ClusterStatus, { stroke: string; fill: string }> = {
    OPEN: { stroke: "#475569", fill: "#94a3b8" },       // slate
    READY: { stroke: "#b45309", fill: "#f59e0b" },      // amber
    BIDDING: { stroke: "#047857", fill: "#10b981" },    // emerald
    CONFIRMING: { stroke: "#1d4ed8", fill: "#3b82f6" }, // blue
    DEAL: { stroke: "#6d28d9", fill: "#8b5cf6" },       // purple
    CLOSED: { stroke: "#4b5563", fill: "#9ca3af" },     // gray
    NO_BID: { stroke: "#b91c1c", fill: "#ef4444" },     // red
    FAILED: { stroke: "#991b1b", fill: "#f87171" },     // red
};

function computeRadius(totalQtl: number): number {
    // Scale radius by total_qtl (min 6, max 20)
    const scaled = 6 + (totalQtl / 50) * 14;
    return Math.max(6, Math.min(20, Math.round(scaled)));
}

/** Reports the zoom level, takes warehouse clicks, and redraws after the map is resized. */
function Watcher({ onZoom, placing, onPlace, tall }: { onZoom: (z: number) => void; placing: boolean; onPlace: (lat: number, lon: number) => void; tall: boolean }) {
    const map = useMapEvents({
        zoomend: () => onZoom(map.getZoom()),
        click: (e) => placing && onPlace(+e.latlng.lat.toFixed(5), +e.latlng.lng.toFixed(5)),
    });
    useEffect(() => { map.invalidateSize(); }, [tall, map]);
    return null;
}

/** Zoomed out: one circle per state, then per district, sized by quantity. Clicking one zooms into it. */
function Groups({ clusters, zoom }: { clusters: Cluster[]; zoom: number }) {
    const map = useMap();
    const byState = zoom <= 6;
    return (
        <>
            {groupBy(clusters, byState ? "state" : "district").map((g) => (
                <CircleMarker
                    key={g.key}
                    center={[g.lat, g.lon]}
                    radius={Math.max(14, Math.min(34, 12 + Math.sqrt(g.qtl)))}
                    pathOptions={{ color: "#064e3b", weight: 2, fillColor: "#10b981", fillOpacity: 0.55 }}
                    eventHandlers={{ click: () => map.flyTo([g.lat, g.lon], byState ? 8 : 11) }}
                >
                    <Tooltip permanent direction="top" offset={[0, -8]} opacity={0.95}>
                        <div className="text-xs"><b>{g.name}</b>: {g.qtl} qtl in {g.count} {g.count === 1 ? "cluster" : "clusters"}</div>
                    </Tooltip>
                </CircleMarker>
            ))}
        </>
    );
}

export const ClusterMap: React.FC<ClusterMapProps> = ({
    clusters,
    selectedId,
    onSelect,
    warehouse,
    placing,
    onPlace,
}) => {
    const [tileError, setTileError] = useState<boolean>(false);
    const [zoom, setZoom] = useState(10);
    const [tall, setTall] = useState(false);

    if (tileError) {
        return (
            <div className="bg-white rounded-xl border border-slate-200 px-4 py-2.5 text-xs text-slate-500 flex items-center justify-between">
                <span>Map unavailable</span>
                <span className="text-[11px] text-slate-400">
                    List view remains active
                </span>
            </div>
        );
    }

    // Center on Mandya/Mysuru default or first cluster's collection point
    const defaultCenter: [number, number] =
        clusters.length > 0
            ? [clusters[0].collection_point.lat, clusters[0].collection_point.lon]
            : [12.56, 76.85];

    return (
        <div className={`bg-white rounded-xl border border-slate-200 shadow-xs overflow-hidden relative z-0 shrink-0 ${tall ? "h-[60vh]" : "h-64"} ${placing ? "ring-2 ring-amber-400" : ""}`}>
            <button type="button" onClick={() => setTall(!tall)} className="absolute right-2 top-2 z-[1000] rounded border border-slate-300 bg-white px-2 py-1 text-xs shadow">
                {tall ? "Smaller map" : "Bigger map"}
            </button>
            <MapContainer
                center={defaultCenter}
                zoom={10}
                scrollWheelZoom={false}
                className="h-full w-full"
            >
                <TileLayer
                    attribution='&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors'
                    url="https://tile.openstreetmap.org/{z}/{x}/{y}.png"
                    eventHandlers={{
                        tileerror: () => setTileError(true),
                    }}
                />

                <Watcher onZoom={setZoom} placing={placing} onPlace={onPlace} tall={tall} />
                {warehouse && (
                    <CircleMarker center={[warehouse.lat, warehouse.lon]} radius={8} pathOptions={{ color: "#78350f", weight: 3, fillColor: "#fbbf24", fillOpacity: 1 }}>
                        <Tooltip direction="top">Your warehouse</Tooltip>
                    </CircleMarker>
                )}
                {zoom < 10 && <Groups clusters={clusters} zoom={zoom} />}
                {zoom >= 10 && clusters.map((c) => {
                    const isSelected = c.id === selectedId;
                    const colors = MARKER_COLORS[c.status] || MARKER_COLORS.OPEN;
                    const radius = computeRadius(c.total_qtl);

                    return (
                        <CircleMarker
                            key={c.id}
                            center={[c.collection_point.lat, c.collection_point.lon]}
                            radius={isSelected ? radius + 3 : radius}
                            pathOptions={{
                                color: isSelected ? "#064e3b" : colors.stroke,
                                weight: isSelected ? 3 : 2,
                                fillColor: colors.fill,
                                fillOpacity: isSelected ? 0.9 : 0.7,
                            }}
                            eventHandlers={{
                                click: () => onSelect(c.id),
                            }}
                        >
                            <Tooltip direction="top" offset={[0, -6]} opacity={0.95}>
                                <div className="text-xs">
                                    <div className="font-bold">
                                        C-{c.code} · {c.crop_name} ({c.status})
                                    </div>
                                    <div>
                                        {c.collection_point.name} ·{" "}
                                        <strong>{(c.total_qtl / 10).toFixed(1)} t</strong> (
                                        {c.total_qtl} qtl)
                                    </div>
                                    {warehouse && <div>{Math.round(km(warehouse, c.collection_point))} km from your warehouse (straight line)</div>}
                                    {c.best_bid && (
                                        <div className="text-emerald-700 font-semibold">
                                            Best bid: {formatINR(c.best_bid.price_per_qtl)}/qtl
                                        </div>
                                    )}
                                </div>
                            </Tooltip>
                        </CircleMarker>
                    );
                })}
            </MapContainer>
        </div>
    );
};