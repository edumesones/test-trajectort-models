"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { signOutAction } from "@/app/actions";

const links = [
  { href: "/", label: "New run" },
  { href: "/runs", label: "History" },
];

export interface NavUser {
  name: string | null;
  email: string | null;
}

/** `authEnabled` false: open demo (no user UI). True: show the user and a sign-out button. */
export function Nav({ authEnabled = false, user = null }: { authEnabled?: boolean; user?: NavUser | null }) {
  const pathname = usePathname();
  const showLinks = !authEnabled || user !== null;
  return (
    <header className="border-b border-border bg-surface">
      <div className="mx-auto flex max-w-5xl flex-wrap items-center justify-between gap-x-4 gap-y-2 px-4 py-3">
        <Link href="/" className="font-semibold tracking-tight">
          Trajectory Eval
        </Link>
        <div className="flex items-center gap-3">
          {showLinks && (
            <nav aria-label="Main">
              <ul className="flex gap-1 text-sm">
                {links.map((l) => {
                  const active = l.href === "/" ? pathname === "/" : pathname.startsWith(l.href);
                  return (
                    <li key={l.href}>
                      <Link
                        href={l.href}
                        aria-current={active ? "page" : undefined}
                        className={`rounded-md px-3 py-1.5 transition-colors ${
                          active ? "bg-surface-2 font-medium text-fg" : "text-muted hover:text-fg"
                        }`}
                      >
                        {l.label}
                      </Link>
                    </li>
                  );
                })}
              </ul>
            </nav>
          )}
          {authEnabled && user && (
            <form action={signOutAction} className="flex items-center gap-2 border-l border-border pl-3 text-sm">
              <span className="max-w-[14rem] truncate text-muted" title={user.email ?? undefined}>
                {user.name ?? user.email ?? "Signed in"}
              </span>
              <button type="submit" className="rounded-md px-2 py-1 text-muted transition-colors hover:bg-surface-2 hover:text-fg">
                Sign out
              </button>
            </form>
          )}
        </div>
      </div>
    </header>
  );
}
