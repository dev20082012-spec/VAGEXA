import type { ObservationList, SourceRecord } from "./api/types";

export const INFRA_MAP_LIMITATION =
  "This map draws stored observations and gateway records. It is not a geographic location. A shared address is not ownership.";

export type InfraMapKind = "domain" | "ip" | "provider" | "asn" | "account";

export type InfraMapNode = {
  id: string;
  kind: InfraMapKind;
  label: string;
};

export type InfraMapEdge = {
  id: string;
  from: string;
  to: string;
  kind: "resolves_to" | "hosted_with" | "announced_by" | "gateway_merchant";
  label: string;
  observed_at: string | null;
};

export type InfraMap = {
  nodes: InfraMapNode[];
  edges: InfraMapEdge[];
  limitation: string;
};

function nodeId(kind: InfraMapKind, value: string): string {
  return `${kind}:${value}`;
}

function addNode(nodes: Map<string, InfraMapNode>, kind: InfraMapKind, label: string): string {
  const id = nodeId(kind, label);
  if (!nodes.has(id)) nodes.set(id, { id, kind, label });
  return id;
}

function text(value: unknown): string | null {
  return typeof value === "string" && value.trim() ? value.trim() : null;
}

export function buildInfraMap(observations: ObservationList, gateway: SourceRecord[]): InfraMap {
  const nodes = new Map<string, InfraMapNode>();
  const edges: InfraMapEdge[] = [];

  for (const row of observations.dns) {
    const domain = addNode(nodes, "domain", row.domain);
    const address = addNode(nodes, "ip", row.rdata);
    edges.push({
      id: `dns:${row.id}`,
      from: domain,
      to: address,
      kind: "resolves_to",
      label: row.rrtype,
      observed_at: row.observed_at,
    });
  }

  for (const row of observations.hosting) {
    if (!row.ip) continue;
    const address = addNode(nodes, "ip", row.ip);
    if (row.provider_name) {
      const provider = addNode(nodes, "provider", row.provider_name);
      edges.push({
        id: `hosting:${row.id}`,
        from: address,
        to: provider,
        kind: "hosted_with",
        label: "hosting note",
        observed_at: row.observed_at,
      });
    }
  }

  for (const row of observations.asn) {
    const address = addNode(nodes, "ip", row.ip);
    const asn = addNode(nodes, "asn", `AS${row.asn}`);
    edges.push({
      id: `asn:${row.id}`,
      from: address,
      to: asn,
      kind: "announced_by",
      label: row.name || "ASN note",
      observed_at: row.observed_at,
    });
  }

  for (const row of gateway) {
    const domainName = text(row.record.merchant_domain);
    const masked = text(row.record.payee_account_masked);
    if (!domainName || !masked) continue;
    const account = addNode(nodes, "account", masked);
    const domain = addNode(nodes, "domain", domainName);
    edges.push({
      id: `gateway:${row.object_id}`,
      from: account,
      to: domain,
      kind: "gateway_merchant",
      label: "gateway record",
      observed_at: row.time.value,
    });
  }

  return {
    nodes: Array.from(nodes.values()).sort((left, right) => left.id.localeCompare(right.id)),
    edges,
    limitation: INFRA_MAP_LIMITATION,
  };
}
