import NextAuth, { type NextAuthConfig } from "next-auth";
import GitHub from "next-auth/providers/github";
import MicrosoftEntraID from "next-auth/providers/microsoft-entra-id";
import type { Provider } from "next-auth/providers";

/**
 * Optional login (Auth.js v5). Off unless AUTH_ENABLED=true; when off nothing here is called
 * and the app behaves as an open demo (browser -> /api/py/* directly).
 *
 * Providers are enabled only when their env vars exist:
 *   Microsoft Entra ID: AUTH_MICROSOFT_ENTRA_ID_ID + AUTH_MICROSOFT_ENTRA_ID_SECRET
 *                       (+ AUTH_MICROSOFT_ENTRA_ID_ISSUER to restrict to one tenant)
 *   GitHub:             AUTH_GITHUB_ID + AUTH_GITHUB_SECRET
 * Optional allowlist: AUTH_ALLOWED_EMAILS="ana@acme.com,@acme.com" (exact emails or @domains).
 */

export function isAuthEnabled(): boolean {
  return process.env.AUTH_ENABLED === "true";
}

export interface ProviderInfo {
  id: string;
  name: string;
}

function buildProviders(): Provider[] {
  const env = process.env;
  const providers: Provider[] = [];
  if (env.AUTH_MICROSOFT_ENTRA_ID_ID && env.AUTH_MICROSOFT_ENTRA_ID_SECRET) {
    providers.push(
      MicrosoftEntraID({
        clientId: env.AUTH_MICROSOFT_ENTRA_ID_ID,
        clientSecret: env.AUTH_MICROSOFT_ENTRA_ID_SECRET,
        // Single-tenant: https://login.microsoftonline.com/<tenant-id>/v2.0/ (default: multi-tenant "common").
        ...(env.AUTH_MICROSOFT_ENTRA_ID_ISSUER ? { issuer: env.AUTH_MICROSOFT_ENTRA_ID_ISSUER } : {}),
      }),
    );
  }
  if (env.AUTH_GITHUB_ID && env.AUTH_GITHUB_SECRET) {
    providers.push(GitHub({ clientId: env.AUTH_GITHUB_ID, clientSecret: env.AUTH_GITHUB_SECRET }));
  }
  return providers;
}

/** Configured providers, for the sign-in page. */
export function configuredProviders(): ProviderInfo[] {
  const env = process.env;
  const list: ProviderInfo[] = [];
  if (env.AUTH_MICROSOFT_ENTRA_ID_ID && env.AUTH_MICROSOFT_ENTRA_ID_SECRET) {
    list.push({ id: "microsoft-entra-id", name: "Microsoft" });
  }
  if (env.AUTH_GITHUB_ID && env.AUTH_GITHUB_SECRET) list.push({ id: "github", name: "GitHub" });
  return list;
}

function isAllowed(email: string | null | undefined): boolean {
  const raw = process.env.AUTH_ALLOWED_EMAILS?.trim();
  if (!raw) return true;
  if (!email) return false;
  const e = email.toLowerCase();
  return raw
    .split(",")
    .map((s) => s.trim().toLowerCase())
    .filter(Boolean)
    .some((rule) => (rule.startsWith("@") ? e.endsWith(rule) : e === rule));
}

/**
 * The identity sent to the Python function as X-Auth-User (docs/internal-auth.md):
 * the user's email (lower-cased), or `<provider>:<account id>` when there is no email.
 */
export function authUserId(user: { email?: string | null; id?: string | null } | undefined): string | null {
  if (!user) return null;
  if (user.email) return user.email.toLowerCase();
  return user.id ?? null;
}

const config: NextAuthConfig = {
  providers: buildProviders(),
  session: { strategy: "jwt", maxAge: 8 * 60 * 60 }, // 8 h: a working day, then sign in again
  pages: { signIn: "/signin", error: "/signin" },
  callbacks: {
    signIn({ user }) {
      return isAllowed(user.email);
    },
    jwt({ token, account }) {
      if (account) token.uid = `${account.provider}:${account.providerAccountId}`;
      return token;
    },
    session({ session, token }) {
      if (session.user && typeof token.uid === "string") session.user.id = token.uid;
      return session;
    },
  },
};

export const { handlers, auth, signIn, signOut } = NextAuth(config);
