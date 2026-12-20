import { describe, expect, it } from "vitest";
import type { ObservationList, SourceRecord } from "./api/types";
import { INFRA_MAP_LIMITATION, buildInfraMap } from "./infraMap";

const empty: ObservationList = {
  data_classification: "synthetic",
  limitation: "stored only",
  registration_reason: "",
  registration_limitation: "",
  certificate_reason: "",
  certificate_limitation: "",
  asn_reason: "",
  asn_limitation: "",
  registration: [],
  certificates: [],
  asn: [],
  dns: [],
  hosting: [],
};

describe("buildInfraMap", () => {
  it("draws stored DNS, hosting, ASN, and gateway rows without inventing a place", () => {
    const observations: ObservationList = {
      ...empty,
      dns: [
        {
          id: "dns-1",
          domain: "syn-a.test",
          rrtype: "A",
          rdata: "203.0.113.50",
          observed_at: "2026-01-15T03:30:20+00:00",
          resolver: "synthetic",
          provenance_id: "p1",
          data_classification: "synthetic",
        },
      ],
      hosting: [
        {
          id: "host-1",
          ip: "203.0.113.50",
          provider_name: "Example Host",
          source_note: "synthetic note",
          observed_at: "2026-01-15T03:31:00+00:00",
          provenance_id: "p2",
          data_classification: "synthetic",
        },
      ],
      asn: [
        {
          id: "asn-1",
          ip: "203.0.113.50",
          asn: 64496,
          name: "Documentation ASN",
          source_record_id: "SYN-ASN-1",
          observed_at: "2026-01-15T03:32:00+00:00",
          source_note: "synthetic note",
          data_classification: "synthetic",
          limitation: "note only",
        },
      ],
    };
    const gateway: SourceRecord[] = [
      {
        object_kind: "gateway_record",
        object_id: "gw-1",
        data_classification: "synthetic",
        time: {
          field: "processed_at",
          value: "2026-01-15T03:30:20+00:00",
          clock: null,
          note: "UTC",
        },
        record: {
          merchant_domain: "syn-a.test",
          payee_account_masked: "****0011",
        },
        provenance: {
          id: "p3",
          source_system: "synthetic_payment_gateway",
          source_reference: "SYN-PG-0001",
          collected_at: "2026-11-22T13:30:00+00:00",
          method_name: "gateway_record.v1",
          data_classification: "synthetic",
        },
      },
    ];

    const map = buildInfraMap(observations, gateway);
    expect(map.limitation).toBe(INFRA_MAP_LIMITATION);
    expect(map.limitation).toContain("not a geographic location");
    expect(map.nodes.map((node) => node.id).sort()).toEqual([
      "account:****0011",
      "asn:AS64496",
      "domain:syn-a.test",
      "ip:203.0.113.50",
      "provider:Example Host",
    ]);
    expect(map.edges.map((edge) => edge.kind).sort()).toEqual([
      "announced_by",
      "gateway_merchant",
      "hosted_with",
      "resolves_to",
    ]);
    expect(JSON.stringify(map)).not.toMatch(/latitude|longitude|city|country/i);
  });

  it("omits a gateway row that has no masked settlement account", () => {
    const gateway: SourceRecord[] = [
      {
        object_kind: "gateway_record",
        object_id: "gw-2",
        data_classification: "synthetic",
        time: {
          field: "processed_at",
          value: "2026-01-15T03:30:20+00:00",
          clock: null,
          note: "UTC",
        },
        record: { merchant_domain: "syn-a.test" },
        provenance: {
          id: "p4",
          source_system: "synthetic_payment_gateway",
          source_reference: "SYN-PG-0002",
          collected_at: "2026-11-22T13:30:00+00:00",
          method_name: "gateway_record.v1",
          data_classification: "synthetic",
        },
      },
    ];
    expect(buildInfraMap(empty, gateway).edges).toEqual([]);
  });
});
