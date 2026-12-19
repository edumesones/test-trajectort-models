import type { Metadata } from "next";
import { RunsTable } from "@/components/RunsTable";

export const metadata: Metadata = { title: "History" };

export default function RunsPage() {
  return <RunsTable />;
}
