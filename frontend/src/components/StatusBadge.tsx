import { AlertCircle, CheckCircle2, Clock, Loader2 } from "lucide-react";

import type { StageStatus } from "../types/workspace";

interface StatusBadgeProps {
  status: StageStatus;
  idleLabel?: string;
  runningLabel?: string;
  completedLabel?: string;
  errorLabel?: string;
}

export function StatusBadge({
  status,
  idleLabel = "Not Run",
  runningLabel = "Processing",
  completedLabel = "Completed",
  errorLabel = "Failed",
}: StatusBadgeProps) {
  if (status === "running") {
    return (
      <span className="badge badge-accent">
        <Loader2 size={12} className="spin" />
        {runningLabel}
      </span>
    );
  }
  if (status === "completed") {
    return (
      <span className="badge badge-success">
        <CheckCircle2 size={12} />
        {completedLabel}
      </span>
    );
  }
  if (status === "error") {
    return (
      <span className="badge badge-danger">
        <AlertCircle size={12} />
        {errorLabel}
      </span>
    );
  }
  return (
    <span className="badge">
      <Clock size={12} />
      {idleLabel}
    </span>
  );
}
