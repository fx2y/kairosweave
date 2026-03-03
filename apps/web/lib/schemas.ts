import { z } from "zod";

const zDateish = z
  .union([z.date(), z.string().datetime()])
  .transform((value) => (value instanceof Date ? value : new Date(value)));

const zUnknownRecord = z.record(z.unknown());

export const TraceOutSchema = z.object({
  id: z.string().uuid(),
  runId: z.string().min(1).optional(),
  policyId: z.string().min(1),
  policyVer: z.number().int(),
  contextBundleHash: z.string().min(1),
  traceparent: z.string().nullable(),
  createdAt: zDateish,
  eventCount: z.number().int().nonnegative(),
});

export const ReplayOutSchema = z.object({
  traceId: z.string().uuid(),
  steps: z.array(
    z.object({
      kind: z.string().min(1),
      seqFrom: z.number().int().positive(),
      seqTo: z.number().int().positive(),
      eventCount: z.number().int().nonnegative(),
    }),
  ),
});

export const AuditOutSchema = z.object({
  traceId: z.string().uuid(),
  viewVer: z.number().int().positive(),
  why: zUnknownRecord,
  evidence: z.array(zUnknownRecord),
  factsAsOf: z.array(z.union([zUnknownRecord, z.null()])),
  approvals: z.array(zUnknownRecord).optional().default([]),
  writes: z.array(z.union([zUnknownRecord, z.null()])),
  policy: zUnknownRecord.optional().default({}),
  asOf: zDateish,
});

export const BundleOutSchema = z.object({
  items: z.array(
    z.object({
      factId: z.string().uuid(),
      score: z.number(),
      channels: z.record(z.number()),
      evidence: z.array(
        z.object({
          contentId: z.string().uuid(),
          span: zUnknownRecord,
          strength: z.number(),
        }),
      ),
      neighbors: z.array(
        z.object({
          factId: z.string().uuid(),
          rel: z.string(),
          weight: z.number(),
        }),
      ),
    }),
  ),
  nextCursor: z.string().nullable().optional(),
  debug: zUnknownRecord.nullable().optional(),
});

export const ScoreboardOutSchema = z.object({
  snapshotId: z.string().uuid(),
  evaluatedAt: zDateish,
  caseCount: z.number().int().nonnegative(),
  hitAt10: z.number(),
  avgLift: z.number(),
  payload: zUnknownRecord,
});
