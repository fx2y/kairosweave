import { Configuration, EntityApi, SystemApi } from "@kairosweave/sdk";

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

export default async function HomePage() {
  const [health, searchResult] = await Promise.all([getHealth(), searchEntities("example")]);

  return (
    <main style={{ fontFamily: "sans-serif", padding: "2rem" }}>
      <h1>Kairosweave</h1>
      <p>Knowledge graph and content intelligence platform.</p>

      <section>
        <h2>System Health</h2>
        <pre>{JSON.stringify(health, null, 2)}</pre>
      </section>

      <section>
        <h2>Entity Search (q=example)</h2>
        <pre>{JSON.stringify(searchResult, null, 2)}</pre>
      </section>
    </main>
  );
}
