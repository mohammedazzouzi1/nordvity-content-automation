import Link from "next/link";

const SECTIONS = [
  {
    href: "/sources",
    title: "Sources",
    description: "View partners and their configured sources, and trigger ingestion.",
  },
  {
    href: "/videos",
    title: "Videos",
    description: "Browse discovered videos, filter by status or source, and view detail.",
  },
  {
    href: "/review",
    title: "Review",
    description: "Accept or reject downloaded videos awaiting a decision.",
  },
];

export default function Home() {
  return (
    <div className="flex flex-col gap-6">
      <div>
        <h1 className="text-2xl font-semibold tracking-tight text-black dark:text-zinc-50">
          Nordvity Content Automation
        </h1>
        <p className="mt-1 text-sm text-zinc-600 dark:text-zinc-400">
          Discover → download → filter/review pipeline dashboard.
        </p>
      </div>
      <div className="grid gap-4 sm:grid-cols-3">
        {SECTIONS.map((section) => (
          <Link
            key={section.href}
            href={section.href}
            className="rounded-lg border border-zinc-200 p-4 transition-colors hover:border-zinc-400 dark:border-zinc-800 dark:hover:border-zinc-600"
          >
            <h2 className="font-medium text-black dark:text-zinc-50">{section.title}</h2>
            <p className="mt-1 text-sm text-zinc-600 dark:text-zinc-400">{section.description}</p>
          </Link>
        ))}
      </div>
    </div>
  );
}
