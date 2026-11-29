import type { Metadata } from "next";
import Link from "next/link";
import "./globals.css";

export const metadata: Metadata = { title: "vx · video editor", description: "Local AI video editing for the agency" };

const NAV = [
  { href: "/", label: "Projects" },
  { href: "/search", label: "Find footage" },
  { href: "/templates", label: "Templates" },
  { href: "/presets", label: "Client looks" },
  { href: "/styles", label: "Styles" },
  { href: "/queue", label: "Queue" },
  { href: "/settings", label: "Settings" },
];

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="en" className="h-full antialiased">
      <body className="flex min-h-full">
        <nav className="sticky top-0 flex h-screen w-44 shrink-0 flex-col gap-1 border-r border-line bg-panel p-3">
          <Link href="/" className="mb-4 px-2 pt-1 text-lg font-semibold tracking-tight">
            vx<span className="text-accent">.</span>
          </Link>
          {NAV.map((n) => (
            <Link key={n.href} href={n.href} className="rounded-md px-2 py-1.5 text-[13px] text-dim hover:bg-raised hover:text-text">
              {n.label}
            </Link>
          ))}
          <p className="mt-auto px-2 text-[11px] leading-relaxed text-dim">Footage stays on this Mac. Only transcripts and small frames go to Claude.</p>
        </nav>
        <main className="min-w-0 flex-1">{children}</main>
      </body>
    </html>
  );
}
