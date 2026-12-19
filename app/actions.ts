"use server";

import { isAuthEnabled, signOut } from "@/auth";

export async function signOutAction(): Promise<void> {
  if (!isAuthEnabled()) return;
  await signOut({ redirectTo: "/signin" });
}
