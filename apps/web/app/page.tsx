import { Configuration, ContextApi, EntityApi, SystemApi } from "@kairosweave/sdk";

import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";

export const dynamic = "force-dynamic";

const API_BASE = process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8000";

async function getHealth() {
  try {
    const api = new SystemApi(new Configuration({ basePath: API_BASE }));
    return await api.healthzHealthzGet();
  } catch {
    return null;
  }
}

async function searchEntities(q: string) {
  try {
    const api = new EntityApi(new Configuration({ basePath: API_BASE }));
    return await api.searchEntitiesApiV1EntitySearchGet({ q });
  } catch {
    return null;
  }
}

async function getContextBundle(q: string) {
  try {
    const api = new ContextApi(new Configuration({ basePath: API_BASE }));
    return await api.contextBundleApiV1ContextPost({
      bundleSpec: { q, k: 5, debug: true },
    });
  } catch {
    return null;
  }
}

export default async function HomePage() {
  const [health, searchResult, contextBundle] = await Promise.all([
    getHealth(),
    searchEntities("example"),
    getContextBundle("evidence"),
  ]);

  return (
    <main className="mx-auto flex min-h-screen w-full max-w-5xl flex-col gap-6 px-6 py-10 md:px-10">
      <header className="space-y-2">
        <p className="text-xs uppercase tracking-[0.24em] text-[color:var(--muted-foreground)]">
          Kairosweave
        </p>
        <h1 className="text-4xl font-bold [font-family:var(--font-heading)] md:text-5xl">
          Contract-first evidence graph.
        </h1>
        <p className="max-w-2xl text-sm text-[color:var(--muted-foreground)] md:text-base">
          Live SDK calls from the Next App Router surface health, entity lookup, and context bundles
          from the same OpenAPI snapshot used by backend verify gates.
        </p>
        <a
          href="/scoreboard"
          className="inline-block text-sm font-semibold text-[color:var(--foreground)] underline underline-offset-4"
        >
          Open Cycle-6 scoreboard →
        </a>
        <a
          href="/facts"
          className="ml-4 inline-block text-sm font-semibold text-[color:var(--foreground)] underline underline-offset-4"
        >
          Open facts mode →
        </a>
      </header>

      <section className="grid gap-4 md:grid-cols-2">
        <Card>
          <CardHeader>
            <CardTitle>System Health</CardTitle>
            <CardDescription>GET /healthz via generated SDK</CardDescription>
          </CardHeader>
          <CardContent>
            <pre className="overflow-x-auto rounded-md bg-[color:var(--muted)]/40 p-3 text-xs">
              {JSON.stringify(health, null, 2)}
            </pre>
          </CardContent>
        </Card>

        <Card>
          <CardHeader>
            <CardTitle>Entity Search</CardTitle>
            <CardDescription>GET /api/v1/entity/search?q=example</CardDescription>
          </CardHeader>
          <CardContent>
            <pre className="overflow-x-auto rounded-md bg-[color:var(--muted)]/40 p-3 text-xs">
              {JSON.stringify(searchResult, null, 2)}
            </pre>
          </CardContent>
        </Card>

        <Card className="md:col-span-2">
          <CardHeader>
            <CardTitle>Context Bundle</CardTitle>
            <CardDescription>
              POST /api/v1/context — hybrid ranked facts ({contextBundle?.items?.length ?? 0} items)
            </CardDescription>
          </CardHeader>
          <CardContent>
            <pre className="overflow-x-auto rounded-md bg-[color:var(--muted)]/40 p-3 text-xs">
              {JSON.stringify(
                { items: contextBundle?.items?.length ?? 0, debug: contextBundle?.debug },
                null,
                2,
              )}
            </pre>
          </CardContent>
        </Card>
      </section>
    </main>
  );
}
