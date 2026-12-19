import type { Metadata } from "next";
import { redirect } from "next/navigation";
import { auth, configuredProviders, isAuthEnabled, signIn } from "@/auth";

export const metadata: Metadata = { title: "Sign in" };

const ERRORS: Record<string, string> = {
  AccessDenied: "This account is not allowed to use this demo. Ask the organizer to add your email or domain.",
  Configuration: "Sign-in is misconfigured on the server. Check the provider settings.",
  Verification: "The sign-in link is no longer valid. Please try again.",
};

/** Only same-origin relative paths, to avoid open redirects. */
function safeCallback(value: string | string[] | undefined): string {
  const v = Array.isArray(value) ? value[0] : value;
  return v && v.startsWith("/") && !v.startsWith("//") && !v.startsWith("/\\") ? v : "/";
}

export default async function SignInPage({
  searchParams,
}: {
  searchParams: Promise<Record<string, string | string[] | undefined>>;
}) {
  if (!isAuthEnabled()) redirect("/");
  const params = await searchParams;
  const callbackUrl = safeCallback(params.callbackUrl);
  if ((await auth())?.user) redirect(callbackUrl);

  const providers = configuredProviders();
  const errorCode = Array.isArray(params.error) ? params.error[0] : params.error;
  const error = errorCode ? (ERRORS[errorCode] ?? "Sign-in failed. Please try again.") : null;

  return (
    <div className="mx-auto max-w-sm space-y-6 pt-8">
      <div className="text-center">
        <h1 className="text-2xl font-semibold tracking-tight">Sign in</h1>
        <p className="mt-1 text-sm text-muted">Sign in to run tasks and see the evaluation history.</p>
      </div>
      {error && (
        <p role="alert" className="rounded-lg border border-fail/40 bg-fail-bg px-4 py-3 text-sm text-fail">
          {error}
        </p>
      )}
      <div className="space-y-3 rounded-lg border border-border bg-surface p-6">
        {providers.length === 0 && (
          <p className="text-sm text-muted">
            No sign-in provider is configured. Set the Microsoft Entra ID or GitHub variables on the server.
          </p>
        )}
        {providers.map((p) => (
          <form
            key={p.id}
            action={async () => {
              "use server";
              await signIn(p.id, { redirectTo: callbackUrl });
            }}
          >
            <button
              type="submit"
              className="w-full rounded-md bg-accent px-4 py-2 text-sm font-medium text-accent-fg transition-opacity hover:opacity-90"
            >
              Continue with {p.name}
            </button>
          </form>
        ))}
      </div>
    </div>
  );
}
