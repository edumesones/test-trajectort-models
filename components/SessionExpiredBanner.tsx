"use client";

import { usePathname } from "next/navigation";
import { useEffect, useState } from "react";
import { AUTH_EXPIRED_EVENT } from "@/lib/api";

/** Shown (only with login enabled) when an API call returns 401: the session has expired. */
export function SessionExpiredBanner() {
  const [expired, setExpired] = useState(false);
  const pathname = usePathname();

  useEffect(() => {
    const onExpired = () => setExpired(true);
    window.addEventListener(AUTH_EXPIRED_EVENT, onExpired);
    return () => window.removeEventListener(AUTH_EXPIRED_EVENT, onExpired);
  }, []);

  if (!expired) return null;
  const href = `/signin?callbackUrl=${encodeURIComponent(pathname || "/")}`;
  return (
    <div role="alert" className="bg-warn-bg px-4 py-2 text-center text-sm text-warn">
      Your session has expired.{" "}
      <a href={href} className="font-semibold underline">
        Sign in again
      </a>
    </div>
  );
}
