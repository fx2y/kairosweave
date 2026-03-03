import { QueryProvider } from "@/providers/query-provider";
import type { Metadata } from "next";

import "./globals.css";

export const metadata: Metadata = {
  title: "Kairosweave",
  description: "Knowledge graph and content intelligence platform",
};

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="en">
      <body className="antialiased">
        <QueryProvider>{children}</QueryProvider>
      </body>
    </html>
  );
}
