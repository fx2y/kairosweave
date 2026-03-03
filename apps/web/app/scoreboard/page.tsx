import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";

export const dynamic = "force-dynamic";

const API_BASE = process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8000";

type Scoreboard = {
  snapshot_id: string;
  evaluated_at: string;
  case_count: number;
  hit_at_10: number;
  avg_lift: number;
  payload: {
    lift_count?: number;
    cases?: Array<{
      trace_id: string;
      hit_at_10: number;
      lift_samples: number;
    }>;
  };
};

async function getScoreboard(): Promise<Scoreboard | null> {
  try {
    const resp = await fetch(`${API_BASE}/api/v1/worldmodel/scoreboard`, {
      cache: "no-store",
    });
    if (!resp.ok) {
      return null;
    }
    return (await resp.json()) as Scoreboard;
  } catch {
    return null;
  }
}

export default async function ScoreboardPage() {
  const board = await getScoreboard();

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
          Snapshot-level C6 metrics (hit@10 and avg lift) from the latest world-model eval run.
        </p>
      </header>

      <section className="grid gap-4 md:grid-cols-3">
        <Card>
          <CardHeader>
            <CardTitle>Snapshot</CardTitle>
            <CardDescription>Evaluated graph snapshot id</CardDescription>
          </CardHeader>
          <CardContent className="text-xs">{board?.snapshot_id ?? "n/a"}</CardContent>
        </Card>

        <Card>
          <CardHeader>
            <CardTitle>Hit@10</CardTitle>
            <CardDescription>Replay precedent overlap</CardDescription>
          </CardHeader>
          <CardContent className="text-2xl font-semibold">
            {board ? board.hit_at_10.toFixed(4) : "n/a"}
          </CardContent>
        </Card>

        <Card>
          <CardHeader>
            <CardTitle>Avg Lift</CardTitle>
            <CardDescription>Observed vs precedent baseline</CardDescription>
          </CardHeader>
          <CardContent className="text-2xl font-semibold">
            {board ? board.avg_lift.toFixed(4) : "n/a"}
          </CardContent>
        </Card>

        <Card className="md:col-span-3">
          <CardHeader>
            <CardTitle>Case Summary</CardTitle>
            <CardDescription>
              {board
                ? `${board.case_count} cases, ${board.payload.lift_count ?? 0} lift samples, evaluated at ${board.evaluated_at}`
                : "No scoreboard rows yet"}
            </CardDescription>
          </CardHeader>
          <CardContent>
            <pre className="overflow-x-auto rounded-md bg-[color:var(--muted)]/40 p-3 text-xs">
              {JSON.stringify(board?.payload?.cases?.slice(0, 10) ?? [], null, 2)}
            </pre>
          </CardContent>
        </Card>
      </section>
    </main>
  );
}
