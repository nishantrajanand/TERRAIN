import type { ComponentState } from "@/types/api";

interface StatusBadgeProps {
  status: ComponentState;
  label?: string;
}

const DEFAULT_LABELS: Record<ComponentState, string> = {
  ok: "Online",
  degraded: "Degraded",
  unavailable: "Unavailable",
  not_configured: "Unconfigured",
};

export function StatusBadge({ status, label }: StatusBadgeProps) {
  return (
    <span className={`badge badge-${status}`}>
      <span className="badge-dot" />
      {label ?? DEFAULT_LABELS[status]}
    </span>
  );
}
