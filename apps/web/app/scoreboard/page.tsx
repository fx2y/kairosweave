"use client";

import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { useScoreboardQuery } from "@/lib/hooks";

export const dynamic = "force-dynamic";

export default function ScoreboardPage() {
  const boardQuery = useScoreboardQuery(null);
  const board = boardQuery.data;

  return (
    <main className="mx-auto flex min-h-screen w-full max-w-5xl flex-col gap-6 px-6 py-10 md:px-10">
      <header className="space-y-2">
        <p className="text-xs uppercase tracking-[0.24em] text-[color:var(--muted-foreground)]">
          Worldmodel
        </p>
        <h1 className="text-4xl font-bold [font-family:var(--font-heading)] md:text-5xl">
          Offline Eval Scoreboard
        </h1>
        <p className="max-w-2xl text-sm text-[color:var(--muted-foreground)] md:text-base">
          Typed React Query + Zod guard over worldmodel scoreboard contract.
        </p>
      </header>

      <section className="grid gap-4 md:grid-cols-3">
        <Card>
          <CardHeader>
            <CardTitle>Snapshot</CardTitle>
            <CardDescription>Evaluated graph snapshot id</CardDescription>
          </CardHeader>
          <CardContent className="text-xs">
            {boardQuery.isError ? "error" : (board?.snapshotId ?? "loading")}
          </CardContent>
        </Card>

        <Card>
          <CardHeader>
            <CardTitle>Hit@10</CardTitle>
            <CardDescription>Replay precedent overlap</CardDescription>
          </CardHeader>
          <CardContent className="text-2xl font-semibold">
            {board ? board.hitAt10.toFixed(4) : "n/a"}
          </CardContent>
        </Card>

        <Card>
          <CardHeader>
            <CardTitle>Avg Lift</CardTitle>
            <CardDescription>Observed vs precedent baseline</CardDescription>
          </CardHeader>
          <CardContent className="text-2xl font-semibold">
            {board ? board.avgLift.toFixed(4) : "n/a"}
          </CardContent>
        </Card>

        <Card className="md:col-span-3">
          <CardHeader>
            <CardTitle>Case Summary</CardTitle>
            <CardDescription>
              {board
                ? `${board.caseCount} cases, evaluated at ${board.evaluatedAt.toISOString()}`
                : "No scoreboard rows yet"}
            </CardDescription>
          </CardHeader>
          <CardContent>
            <pre className="overflow-x-auto rounded-md bg-[color:var(--muted)]/40 p-3 text-xs">
              {JSON.stringify(board?.payload ?? {}, null, 2)}
            </pre>
          </CardContent>
        </Card>
      </section>
    </main>
  );
}
