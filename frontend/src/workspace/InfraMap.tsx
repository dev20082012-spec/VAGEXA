import cytoscape from "cytoscape";
import { useEffect, useMemo, useRef } from "react";
import type { ObservationList, SourceRecord } from "../api/types";
import { buildInfraMap, type InfraMapKind } from "../infraMap";
import { Empty, Panel } from "../ui";

const STYLE: cytoscape.StylesheetJson = [
  {
    selector: "node",
    style: {
      label: "data(label)",
      "font-size": 10,
      color: "#142033",
      "text-valign": "bottom",
      "text-margin-y": 4,
      "text-background-color": "#fbfcfd",
      "text-background-opacity": 0.92,
      "text-background-padding": "1px",
      "border-width": 2,
      width: 28,
      height: 28,
    },
  },
  {
    selector: "node.n-account",
    style: { shape: "ellipse", "background-color": "#e6eef7", "border-color": "#1f3a5f" },
  },
  {
    selector: "node.n-domain",
    style: {
      shape: "diamond",
      "background-color": "#d8eef2",
      "border-color": "#0b6e82",
      width: 36,
      height: 36,
    },
  },
  {
    selector: "node.n-ip",
    style: {
      shape: "hexagon",
      "background-color": "#eef1f5",
      "border-color": "#5a6a7f",
      width: 32,
      height: 28,
    },
  },
  {
    selector: "node.n-provider",
    style: {
      shape: "round-rectangle",
      "background-color": "#f4f1fa",
      "border-color": "#5b4a9a",
      width: 46,
      height: 22,
    },
  },
  {
    selector: "node.n-asn",
    style: {
      shape: "barrel",
      "background-color": "#fcf1de",
      "border-color": "#925600",
      width: 40,
      height: 24,
    },
  },
  {
    selector: "edge",
    style: {
      width: 1.6,
      "line-color": "#8696ab",
      "target-arrow-color": "#8696ab",
      "target-arrow-shape": "triangle",
      "curve-style": "bezier",
      "font-size": 9,
      color: "#33445a",
      label: "data(label)",
      "text-background-color": "#fbfcfd",
      "text-background-opacity": 1,
      "text-rotation": "autorotate",
    },
  },
  {
    selector: "edge.k-gateway_merchant",
    style: { width: 3, "line-color": "#1d7348", "target-arrow-color": "#1d7348" },
  },
  {
    selector: "edge.k-hosted_with",
    style: { "line-style": "dotted", "line-color": "#8b7fb8", "target-arrow-color": "#8b7fb8" },
  },
  {
    selector: "edge.k-announced_by",
    style: { "line-style": "dashed", "line-color": "#c98a1a", "target-arrow-color": "#c98a1a" },
  },
];

export function InfraMap({
  observations,
  gateway,
  onSelect,
}: {
  observations: ObservationList;
  gateway: SourceRecord[];
  onSelect: (kind: "domain" | "ip", value: string) => void;
}) {
  const canvas = useRef<HTMLDivElement | null>(null);
  const map = useMemo(() => buildInfraMap(observations, gateway), [observations, gateway]);

  useEffect(() => {
    if (!canvas.current || map.nodes.length === 0) return;
    const cy = cytoscape({
      container: canvas.current,
      elements: [
        ...map.nodes.map((node) => ({
          data: { id: node.id, label: node.label, kind: node.kind },
          classes: `n-${node.kind}`,
        })),
        ...map.edges.map((edge) => ({
          data: { id: edge.id, source: edge.from, target: edge.to, label: edge.label },
          classes: `k-${edge.kind}`,
        })),
      ],
      style: STYLE,
      layout: {
        name: "breadthfirst",
        directed: true,
        padding: 28,
        spacingFactor: 1.15,
        animate: false,
        fit: true,
      },
      wheelSensitivity: 0.2,
      minZoom: 0.25,
      maxZoom: 2.5,
    });
    cy.on("tap", "node", (event) => {
      const kind = String(event.target.data("kind")) as InfraMapKind;
      const label = String(event.target.data("label"));
      if (kind === "domain" || kind === "ip") onSelect(kind, label);
    });
    return () => {
      cy.destroy();
    };
  }, [map, onSelect]);

  return (
    <Panel
      title="Infrastructure map"
      subtitle="Accounts, domains, addresses, hosting notes, and ASN notes from stored rows"
    >
      <p className="notice caution">{map.limitation}</p>
      {map.nodes.length === 0 ? (
        <Empty>No stored observation is available to draw.</Empty>
      ) : (
        <div
          ref={canvas}
          className="infra-map"
          role="img"
          aria-label="Infrastructure map of stored observations"
        />
      )}
      <p className="legend">
        <span>Account to domain: gateway record</span>
        <span>Domain to address: DNS observation</span>
        <span>Address to provider: hosting note</span>
        <span>Address to ASN: stored ASN note</span>
      </p>
    </Panel>
  );
}
