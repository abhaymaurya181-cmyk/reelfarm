import { JobView } from "@/components/job-view";

// Read env at request time (not build time), so one image works everywhere.
export const dynamic = "force-dynamic";

export default async function JobPage({ params }: { params: Promise<{ id: string }> }) {
  const { id } = await params;
  return <JobView id={id} grafanaUrl={process.env.GRAFANA_URL ?? "http://localhost:3000"} />;
}
