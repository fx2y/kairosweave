"use client";

import { contextApi, tracesApi, worldmodelApi } from "@/lib/api";
import { queryKeys } from "@/lib/query-keys";
import {
  AuditOutSchema,
  BundleOutSchema,
  ReplayOutSchema,
  ScoreboardOutSchema,
  TraceOutSchema,
} from "@/lib/schemas";
import { useQuery } from "@tanstack/react-query";

export function useFactsQuery(q: string, asOf: string | null) {
  return useQuery({
    queryKey: queryKeys.facts(q, asOf),
    queryFn: async () =>
      BundleOutSchema.parse(
        await contextApi.contextBundleApiV1ContextPost({
          bundleSpec: {
            q,
            asOf: asOf ? new Date(asOf) : undefined,
            k: 200,
            debug: true,
            includeNeighbors: true,
          },
        }),
      ),
    enabled: q.trim().length > 0,
  });
}

export function useTraceQuery(traceId: string) {
  return useQuery({
    queryKey: queryKeys.trace(traceId),
    queryFn: async () =>
      TraceOutSchema.parse(await tracesApi.getTraceApiV1TracesTraceIdGet({ traceId })),
    enabled: traceId.length > 0,
  });
}

export function useReplayQuery(traceId: string) {
  return useQuery({
    queryKey: queryKeys.replay(traceId),
    queryFn: async () =>
      ReplayOutSchema.parse(await tracesApi.getReplayApiV1TracesTraceIdReplayGet({ traceId })),
    enabled: traceId.length > 0,
  });
}

export function useAuditQuery(traceId: string, asOf: string | null, viewVer = 1) {
  return useQuery({
    queryKey: queryKeys.audit(traceId, asOf, viewVer),
    queryFn: async () =>
      AuditOutSchema.parse(
        await tracesApi.getAuditApiV1TracesTraceIdAuditGet({
          traceId,
          asOf,
          viewVer,
        }),
      ),
    enabled: traceId.length > 0,
  });
}

export function useScoreboardQuery(snapshotId: string | null) {
  return useQuery({
    queryKey: queryKeys.scoreboard(snapshotId),
    queryFn: async () =>
      ScoreboardOutSchema.parse(
        await worldmodelApi.scoreboardApiV1WorldmodelScoreboardGet({
          snapshotId,
        }),
      ),
  });
}
