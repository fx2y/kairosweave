"use client";

import "@xyflow/react/dist/style.css";

import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { useAuditQuery, useReplayQuery, useTraceQuery } from "@/lib/hooks";
import { Background, Controls, type Edge, type Node, ReactFlow } from "@xyflow/react";
import Link from "next/link";
import { usePathname, useRouter, useSearchParams } from "next/navigation";
import {
  type ChangeEvent,
  type KeyboardEvent as ReactKeyboardEvent,
  useCallback,
  useEffect,
  useMemo,
  useRef,
  useState,
} from "react";

function toDatetimeLocalInput(value: string | null): string {
  if (!value) {
    return "";
  }
  const dt = new Date(value);
  if (Number.isNaN(dt.getTime())) {
    return "";
  }
  const local = new Date(dt.getTime() - dt.getTimezoneOffset() * 60_000);
  return local.toISOString().slice(0, 16);
}

export default function TraceDetailPage() {
  const router = useRouter();
  const pathname = usePathname();
  const params = useSearchParams();
  const traceId = pathname.split("/").at(-1) ?? "";
  const tab = params.get("tab") ?? "replay";
  const asOf = params.get("asof");
  const compareAsOf = params.get("compare");
  const fromSeq = Number(params.get("from") ?? "0");
  const toSeq = Number(params.get("to") ?? "0");

  const [paletteOpen, setPaletteOpen] = useState(false);
  const [selectedIdx, setSelectedIdx] = useState(0);
  const asOfInputRef = useRef<HTMLInputElement>(null);

  const traceQuery = useTraceQuery(traceId);
  const replayQuery = useReplayQuery(traceId);
  const auditQuery = useAuditQuery(traceId, asOf, 1);
  const compareAuditQuery = useAuditQuery(traceId, compareAsOf, 1);

  const replaySteps = replayQuery.data?.steps ?? [];
  const clampedIdx = Math.max(0, Math.min(selectedIdx, Math.max(0, replaySteps.length - 1)));
  const selectedStep = replaySteps[clampedIdx];

  const setParams = (patch: Record<string, string | null>) => {
    const next = new URLSearchParams(params.toString());
    for (const [key, value] of Object.entries(patch)) {
      if (!value) {
        next.delete(key);
      } else {
        next.set(key, value);
      }
    }
    router.replace(`${pathname}?${next.toString()}`, { scroll: false });
  };

  const downloadAudit = useCallback(() => {
    if (!auditQuery.data) {
      return;
    }
    const blob = new Blob([JSON.stringify(auditQuery.data, null, 2)], {
      type: "application/json",
    });
    const href = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = href;
    a.download = `${traceId}-audit.json`;
    a.click();
    URL.revokeObjectURL(href);
  }, [auditQuery.data, traceId]);

  useEffect(() => {
    const handler = (event: KeyboardEvent) => {
      if ((event.metaKey || event.ctrlKey) && event.key.toLowerCase() === "k") {
        event.preventDefault();
        setPaletteOpen((open) => !open);
        return;
      }
      if (event.key.toLowerCase() === "j") {
        event.preventDefault();
        setSelectedIdx((idx) => Math.min(idx + 1, Math.max(0, replaySteps.length - 1)));
        return;
      }
      if (event.key.toLowerCase() === "k" && !event.metaKey && !event.ctrlKey) {
        event.preventDefault();
        setSelectedIdx((idx) => Math.max(0, idx - 1));
        return;
      }
      if (event.key.toLowerCase() === "y") {
        event.preventDefault();
        downloadAudit();
        return;
      }
      if (event.key.toLowerCase() === "t") {
        event.preventDefault();
        asOfInputRef.current?.focus();
      }
    };
    window.addEventListener("keydown", handler);
    return () => window.removeEventListener("keydown", handler);
  }, [downloadAudit, replaySteps.length]);

  const graph = useMemo(() => {
    const nodes: Node[] = replaySteps.map((step, idx) => ({
      id: `step-${idx}`,
      position: { x: 220 * idx, y: 40 },
      data: { label: `${step.kind} [${step.seqFrom}-${step.seqTo}]` },
      type: "default",
    }));
    const evidenceNodes = (auditQuery.data?.evidence ?? []).slice(0, 12).map((ev, idx) => ({
      id: `ev-${idx}`,
      position: { x: 220 * idx, y: 260 },
      data: { label: `evidence:${String(ev.content_id ?? ev.contentId ?? idx).slice(0, 8)}` },
      type: "default",
    }));
    const edges: Edge[] = replaySteps.slice(1).map((_, idx) => ({
      id: `step-edge-${idx}`,
      source: `step-${idx}`,
      target: `step-${idx + 1}`,
      animated: true,
    }));
    if (nodes.length > 0) {
      for (let idx = 0; idx < evidenceNodes.length; idx += 1) {
        edges.push({
          id: `evidence-edge-${idx}`,
          source: "step-0",
          target: evidenceNodes[idx].id,
          style: { strokeDasharray: "6 4" },
        });
      }
    }
    return { nodes: [...nodes, ...evidenceNodes], edges };
  }, [replaySteps, auditQuery.data]);

  const diff = useMemo(() => {
    if (!auditQuery.data || !compareAuditQuery.data) {
      return null;
    }
    return {
      writes: auditQuery.data.writes.length - compareAuditQuery.data.writes.length,
      evidence: auditQuery.data.evidence.length - compareAuditQuery.data.evidence.length,
      facts:
        auditQuery.data.factsAsOf.filter(Boolean).length -
        compareAuditQuery.data.factsAsOf.filter(Boolean).length,
    };
  }, [auditQuery.data, compareAuditQuery.data]);

  const onScrubRange = (
    event: ReactKeyboardEvent<HTMLInputElement> | ChangeEvent<HTMLInputElement>,
  ) => {
    const hours = Number(event.currentTarget.value);
    const ts = new Date(Date.now() - hours * 3600_000).toISOString();
    setParams({ asof: ts });
  };

  return (
    <main className="mx-auto flex min-h-screen w-full max-w-7xl flex-col gap-6 px-6 py-10 md:px-10">
      <header className="space-y-2">
        <p className="text-xs uppercase tracking-[0.24em] text-[color:var(--muted-foreground)]">
          Trace Replay
        </p>
        <h1 className="text-3xl font-bold [font-family:var(--font-heading)] md:text-4xl">
          {traceId}
        </h1>
        <p className="text-sm text-[color:var(--muted-foreground)]">
          Hotkeys: <kbd>Cmd/Ctrl+K</kbd> palette, <kbd>J</kbd>/<kbd>K</kbd> step nav, <kbd>Y</kbd>{" "}
          audit export, <kbd>T</kbd> as_of focus.
        </p>
        <div className="flex gap-3 text-sm">
          <Link href="/" className="underline underline-offset-4">
            Home
          </Link>
          <Link href="/facts" className="underline underline-offset-4">
            Facts
          </Link>
        </div>
      </header>

      <Card>
        <CardHeader>
          <CardTitle>Timeline</CardTitle>
          <CardDescription>URL-driven as_of scrub and A/B diff</CardDescription>
        </CardHeader>
        <CardContent className="grid gap-3 md:grid-cols-3">
          <input
            ref={asOfInputRef}
            type="datetime-local"
            value={toDatetimeLocalInput(asOf)}
            onChange={(event) =>
              setParams({
                asof: event.target.value ? new Date(event.target.value).toISOString() : null,
              })
            }
            className="rounded-md border border-[color:var(--border)] bg-transparent px-3 py-2 text-sm"
          />
          <input
            type="datetime-local"
            value={toDatetimeLocalInput(compareAsOf)}
            onChange={(event) =>
              setParams({
                compare: event.target.value ? new Date(event.target.value).toISOString() : null,
              })
            }
            className="rounded-md border border-[color:var(--border)] bg-transparent px-3 py-2 text-sm"
          />
          <input type="range" min={0} max={168} defaultValue={0} onChange={onScrubRange} />
          <pre className="md:col-span-3 rounded-md bg-[color:var(--muted)]/40 p-3 text-xs">
            {JSON.stringify(diff ?? { note: "set compare as_of for diff" }, null, 2)}
          </pre>
        </CardContent>
      </Card>

      <div className="grid gap-4 md:grid-cols-3">
        <Card className="md:col-span-2">
          <CardHeader>
            <CardTitle>Replay</CardTitle>
            <CardDescription>
              {traceQuery.data
                ? `policy=${traceQuery.data.policyId} v${traceQuery.data.policyVer} events=${traceQuery.data.eventCount}`
                : "loading trace..."}
            </CardDescription>
          </CardHeader>
          <CardContent className="space-y-2">
            <div className="flex flex-wrap gap-2">
              {["replay", "audit", "graph"].map((mode) => (
                <button
                  key={mode}
                  type="button"
                  className="rounded-md border border-[color:var(--border)] px-3 py-1 text-sm"
                  onClick={() => setParams({ tab: mode })}
                >
                  {mode === tab ? `● ${mode}` : mode}
                </button>
              ))}
              <button
                type="button"
                className="rounded-md border border-[color:var(--border)] px-3 py-1 text-sm"
                onClick={downloadAudit}
              >
                Audit packet
              </button>
            </div>

            {tab === "replay" && (
              <ol className="space-y-2">
                {replaySteps.map((step, idx) => (
                  <li
                    key={`${step.seqFrom}-${step.seqTo}`}
                    className={`rounded-md border px-3 py-2 text-sm ${idx === clampedIdx ? "border-black" : "border-[color:var(--border)]"}`}
                  >
                    <button type="button" onClick={() => setSelectedIdx(idx)}>
                      {step.kind} ({step.seqFrom}-{step.seqTo})
                    </button>
                    <span className="mx-2">|</span>
                    <Link
                      href={`/traces/${traceId}?tab=replay&from=${step.seqFrom}&to=${step.seqTo}${asOf ? `&asof=${encodeURIComponent(asOf)}` : ""}`}
                      className="underline underline-offset-4"
                    >
                      deep link
                    </Link>
                  </li>
                ))}
              </ol>
            )}

            {tab === "audit" && (
              <pre className="overflow-x-auto rounded-md bg-[color:var(--muted)]/40 p-3 text-xs">
                {JSON.stringify(auditQuery.data ?? { loading: true }, null, 2)}
              </pre>
            )}

            {tab === "graph" && (
              <div className="h-[420px] rounded-md border border-[color:var(--border)]">
                <ReactFlow nodes={graph.nodes} edges={graph.edges} fitView>
                  <Background />
                  <Controls />
                </ReactFlow>
              </div>
            )}
          </CardContent>
        </Card>

        <Card>
          <CardHeader>
            <CardTitle>Selection</CardTitle>
            <CardDescription>Seq range from URL/deep link</CardDescription>
          </CardHeader>
          <CardContent>
            <pre className="rounded-md bg-[color:var(--muted)]/40 p-3 text-xs">
              {JSON.stringify(
                {
                  selectedStep: selectedStep
                    ? `${selectedStep.kind}:${selectedStep.seqFrom}-${selectedStep.seqTo}`
                    : null,
                  fromSeq,
                  toSeq,
                },
                null,
                2,
              )}
            </pre>
          </CardContent>
        </Card>
      </div>

      {paletteOpen && (
        <dialog open className="fixed inset-0 bg-black/30 p-6">
          <Card className="mx-auto max-w-md">
            <CardHeader>
              <CardTitle>Command Palette</CardTitle>
              <CardDescription>Keyboard-first trace operations</CardDescription>
            </CardHeader>
            <CardContent className="space-y-2 text-sm">
              <button
                type="button"
                className="block w-full text-left"
                onClick={() => setParams({ tab: "replay" })}
              >
                Replay view
              </button>
              <button
                type="button"
                className="block w-full text-left"
                onClick={() => setParams({ tab: "audit" })}
              >
                Audit view
              </button>
              <button
                type="button"
                className="block w-full text-left"
                onClick={() => setParams({ tab: "graph" })}
              >
                Graph view
              </button>
              <button type="button" className="block w-full text-left" onClick={downloadAudit}>
                Download audit JSON
              </button>
              <button
                type="button"
                className="block w-full text-left"
                onClick={() => setPaletteOpen(false)}
              >
                Close
              </button>
            </CardContent>
          </Card>
        </dialog>
      )}
    </main>
  );
}
