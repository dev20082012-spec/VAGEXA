export const NETWORK_LEGEND =
  "Statement transfer (verified). Edges are labelled verified, inferred, or hypothesis.";

export function residualQuestion(reason: string, masked: string): string | null {
  if (reason === "outside_horizon") {
    return `Where did the value held by ${masked} go after the trace horizon?`;
  }
  if (reason === "no_onward_record") {
    return `No statement is loaded for ${masked}. Request it.`;
  }
  return null;
}
