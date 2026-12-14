import { JobsTable } from "@/components/jobs-table";
import { NewJobForm } from "@/components/new-job-form";

export default function Home() {
  return (
    <div className="grid gap-6 lg:grid-cols-[1fr_20rem]">
      <JobsTable />
      <NewJobForm />
    </div>
  );
}
