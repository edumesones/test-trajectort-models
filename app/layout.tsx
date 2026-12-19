import type { Metadata, Viewport } from "next";
import { Nav } from "@/components/Nav";
import "./globals.css";

export const metadata: Metadata = {
  title: { default: "Trajectory Eval", template: "%s · Trajectory Eval" },
  description: "Run an LLM agent on a task and judge its trajectory with Raven 1.",
};

export const viewport: Viewport = {
  themeColor: [
    { media: "(prefers-color-scheme: light)", color: "#ffffff" },
    { media: "(prefers-color-scheme: dark)", color: "#171a20" },
  ],
};

export default function RootLayout({ children }: Readonly<{ children: React.ReactNode }>) {
  const mock = process.env.NEXT_PUBLIC_USE_MOCK === "1";
  return (
    <html lang="en">
      <body className="min-h-screen">
        <a
          href="#main"
          className="sr-only focus:not-sr-only focus:absolute focus:top-2 focus:left-2 focus:z-50 focus:rounded focus:bg-surface focus:px-3 focus:py-2"
        >
          Skip to content
        </a>
        <Nav />
        {mock && (
          <div className="bg-warn-bg px-4 py-1.5 text-center text-xs text-warn">
            Mock mode: showing sample data (NEXT_PUBLIC_USE_MOCK=1)
          </div>
        )}
        <main id="main" className="mx-auto max-w-5xl px-4 py-6 sm:py-8">
          {children}
        </main>
      </body>
    </html>
  );
}
