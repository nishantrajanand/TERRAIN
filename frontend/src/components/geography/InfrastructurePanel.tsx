import { X } from "lucide-react";

interface Props {
  counts: Record<string, number>;
  selected: string[];
  onToggle: (category: string) => void;
  onClose: () => void;
}

export function InfrastructurePanel({ counts, selected, onToggle, onClose }: Props) {
  const rows = Object.entries(counts).sort((a, b) => b[1] - a[1]);
  return (
    <section className="infra-panel" aria-label="Infrastructure">
      <header>
        <strong>Infrastructure</strong>
        <button type="button" className="btn btn-ghost" onClick={onClose} aria-label="Close infrastructure">
          <X size={14} />
        </button>
      </header>
      {rows.length === 0 ? (
        <p className="muted-note">No mapped infrastructure loaded. Load map data for this area.</p>
      ) : (
        <>
          <p className="muted-note">Select types to show only those. None selected shows all.</p>
          {rows.map(([category, count]) => (
            <label key={category}>
              <input type="checkbox" checked={selected.includes(category)} onChange={() => onToggle(category)} />
              <span>{category.replace(/_/g, " ")}</span>
              <span>{count}</span>
            </label>
          ))}
        </>
      )}
    </section>
  );
}
