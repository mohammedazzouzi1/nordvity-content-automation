"use client";

import Link from "next/link";
import { useEffect, useState } from "react";

import { ApiError, getPartners } from "@/lib/api-client";
import type { PartnerRead } from "@/lib/types";
import { EmptyState } from "@/components/EmptyState";
import { ErrorState } from "@/components/ErrorState";
import { LoadingState } from "@/components/LoadingState";
import { StatusBadge } from "@/components/StatusBadge";

export default function SourcesPage() {
  const [partners, setPartners] = useState<PartnerRead[] | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let cancelled = false;
    getPartners()
      .then((data) => {
        if (!cancelled) setPartners(data);
      })
      .catch((err: unknown) => {
        if (!cancelled) {
          setError(err instanceof ApiError ? err.message : "Failed to load partners");
        }
      });
    return () => {
      cancelled = true;
    };
  }, []);

  return (
    <div className="flex flex-col gap-6">
      <h1 className="text-xl font-semibold tracking-tight text-black dark:text-zinc-50">
        Sources
      </h1>

      {error && <ErrorState message={error} />}
      {!error && partners === null && <LoadingState />}
      {!error && partners !== null && partners.length === 0 && (
        <EmptyState message="No partners exist yet." />
      )}

      {!error &&
        partners !== null &&
        partners.map((partner) => (
          <section key={partner.id} className="flex flex-col gap-3">
            <h2 className="font-medium text-black dark:text-zinc-50">{partner.name}</h2>
            {partner.sources.length === 0 ? (
              <EmptyState message="This partner has no sources yet." />
            ) : (
              <ul className="flex flex-col gap-2">
                {partner.sources.map((source) => (
                  <li key={source.id}>
                    <Link
                      href={`/sources/${source.id}`}
                      className="flex items-center justify-between gap-4 rounded-lg border border-zinc-200 px-4 py-3 transition-colors hover:border-zinc-400 dark:border-zinc-800 dark:hover:border-zinc-600"
                    >
                      <div className="flex flex-col gap-0.5">
                        <span className="text-sm font-medium text-black dark:text-zinc-50">
                          {source.profile_url}
                        </span>
                        <span className="text-xs text-zinc-500 dark:text-zinc-400">
                          {source.platform}
                          {source.external_id ? ` · ${source.external_id}` : ""}
                        </span>
                      </div>
                      <StatusBadge status={source.is_active ? "active" : "inactive"} />
                    </Link>
                  </li>
                ))}
              </ul>
            )}
          </section>
        ))}
    </div>
  );
}
