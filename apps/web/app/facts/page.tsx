"use client";

import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { useFactsQuery } from "@/lib/hooks";
import { type ColumnDef, flexRender, getCoreRowModel, useReactTable } from "@tanstack/react-table";
import { useVirtualizer } from "@tanstack/react-virtual";
import Link from "next/link";
import { useMemo, useRef, useState } from "react";

type FactRow = {
  factId: string;
  score: number;
  evidenceCount: number;
  neighborCount: number;
};

const columns: ColumnDef<FactRow>[] = [
  {
    accessorKey: "factId",
    header: "Fact ID",
    cell: ({ row }) => (
      <span className="font-mono text-xs">{row.original.factId.slice(0, 12)}...</span>
    ),
  },
  {
    accessorKey: "score",
    header: "Score",
    cell: ({ row }) => row.original.score.toFixed(4),
  },
  {
    accessorKey: "evidenceCount",
    header: "Evidence",
  },
  {
    accessorKey: "neighborCount",
    header: "Neighbors",
  },
];

export default function FactsPage() {
  const [q, setQ] = useState("evidence");
  const [asOf, setAsOf] = useState("");
  const asOfIso = asOf ? new Date(asOf).toISOString() : null;
  const factsQuery = useFactsQuery(q, asOfIso);
  const rows = useMemo<FactRow[]>(
    () =>
      (factsQuery.data?.items ?? []).map((item) => ({
        factId: item.factId,
        score: item.score,
        evidenceCount: item.evidence.length,
        neighborCount: item.neighbors.length,
      })),
    [factsQuery.data],
  );

  const table = useReactTable({
    data: rows,
    columns,
    getCoreRowModel: getCoreRowModel(),
  });
  const tableRows = table.getRowModel().rows;
  const parentRef = useRef<HTMLDivElement>(null);
  const rowVirtualizer = useVirtualizer({
    count: tableRows.length,
    getScrollElement: () => parentRef.current,
    estimateSize: () => 42,
    overscan: 8,
  });

  return (
    <main className="mx-auto flex min-h-screen w-full max-w-6xl flex-col gap-6 px-6 py-10 md:px-10">
      <header className="space-y-2">
        <p className="text-xs uppercase tracking-[0.24em] text-[color:var(--muted-foreground)]">
          Facts Mode
        </p>
        <h1 className="text-4xl font-bold [font-family:var(--font-heading)] md:text-5xl">
          Virtualized Fact Table
        </h1>
        <p className="text-sm text-[color:var(--muted-foreground)]">
          TanStack Table + Virtual over typed context bundle data.
        </p>
        <Link href="/" className="text-sm underline underline-offset-4">
          Home
        </Link>
      </header>

      <Card>
        <CardHeader>
          <CardTitle>Query</CardTitle>
          <CardDescription>Deterministic query key: q + as_of</CardDescription>
        </CardHeader>
        <CardContent className="flex flex-col gap-3 md:flex-row">
          <input
            className="rounded-md border border-[color:var(--border)] bg-transparent px-3 py-2 text-sm"
            value={q}
            onChange={(event) => setQ(event.target.value)}
            placeholder="query text"
          />
          <input
            type="datetime-local"
            className="rounded-md border border-[color:var(--border)] bg-transparent px-3 py-2 text-sm"
            value={asOf}
            onChange={(event) => setAsOf(event.target.value)}
          />
          <button
            type="button"
            className="rounded-md border border-[color:var(--border)] px-3 py-2 text-sm"
            onClick={() => setAsOf("")}
          >
            Clear as_of
          </button>
        </CardContent>
      </Card>

      <Card>
        <CardHeader>
          <CardTitle>Rows</CardTitle>
          <CardDescription>
            {factsQuery.isLoading
              ? "loading..."
              : `${rows.length} rows (virtualized body, stable ids by factId)`}
          </CardDescription>
        </CardHeader>
        <CardContent>
          <div className="grid grid-cols-4 gap-3 border-b border-[color:var(--border)] pb-2 text-xs font-semibold uppercase">
            {table.getHeaderGroups()[0]?.headers.map((header) => (
              <div key={header.id}>
                {header.isPlaceholder
                  ? null
                  : flexRender(header.column.columnDef.header, header.getContext())}
              </div>
            ))}
          </div>
          <div ref={parentRef} className="h-[480px] overflow-auto">
            <div
              className="relative w-full"
              style={{ height: `${rowVirtualizer.getTotalSize()}px` }}
            >
              {rowVirtualizer.getVirtualItems().map((virtualRow) => {
                const row = tableRows[virtualRow.index];
                return (
                  <div
                    key={row.id}
                    className="absolute grid w-full grid-cols-4 gap-3 border-b border-[color:var(--border)]/60 px-1 py-2 text-sm"
                    style={{ transform: `translateY(${virtualRow.start}px)` }}
                  >
                    {row.getVisibleCells().map((cell) => (
                      <div key={cell.id}>
                        {flexRender(cell.column.columnDef.cell, cell.getContext())}
                      </div>
                    ))}
                  </div>
                );
              })}
            </div>
          </div>
        </CardContent>
      </Card>
    </main>
  );
}
