export const queryKeys = {
  facts: (q: string, asOf: string | null) => ["facts", q, asOf ?? "none"] as const,
  trace: (traceId: string) => ["trace", traceId] as const,
  replay: (traceId: string) => ["trace-replay", traceId] as const,
  audit: (traceId: string, asOf: string | null, viewVer: number) =>
    ["trace-audit", traceId, asOf ?? "none", viewVer] as const,
  scoreboard: (snapshotId: string | null) => ["scoreboard", snapshotId ?? "latest"] as const,
};
