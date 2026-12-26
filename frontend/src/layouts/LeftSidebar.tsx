import { Bot, Building2, Car, CloudSun, Compass, Layers, PanelLeftClose, PanelLeftOpen, Settings, ShieldAlert } from "lucide-react";

export type NavSection =
  | "explore" | "layers" | "environment" | "traffic"
  | "disasters" | "infrastructure" | "assistant" | "settings";

const ITEMS: { id: NavSection; label: string; icon: typeof Compass }[] = [
  { id: "explore", label: "Explore", icon: Compass },
  { id: "layers", label: "Layers", icon: Layers },
  { id: "environment", label: "Environment", icon: CloudSun },
  { id: "traffic", label: "Traffic", icon: Car },
  { id: "disasters", label: "Disasters", icon: ShieldAlert },
  { id: "infrastructure", label: "Infrastructure", icon: Building2 },
  { id: "assistant", label: "AI Assistant", icon: Bot },
  { id: "settings", label: "Settings", icon: Settings },
];

interface LeftSidebarProps {
  active: NavSection;
  collapsed: boolean;
  onToggleCollapse: () => void;
  onSelect: (id: NavSection) => void;
}

export function LeftSidebar({ active, collapsed, onToggleCollapse, onSelect }: LeftSidebarProps) {
  return (
    <aside className={`nav-rail ${collapsed ? "collapsed" : ""}`} aria-label="Sections">
      {ITEMS.map(({ id, label, icon: Icon }) => (
        <button
          key={id}
          type="button"
          className={`rail-item ${active === id ? "active" : ""}`}
          onClick={() => onSelect(id)}
          title={label}
          aria-label={label}
          aria-current={active === id ? "page" : undefined}
        >
          <Icon size={16} />
          {!collapsed && <span>{label}</span>}
        </button>
      ))}
      <button
        type="button"
        className="rail-item rail-collapse"
        onClick={onToggleCollapse}
        aria-label={collapsed ? "Expand sidebar" : "Collapse sidebar"}
        title={collapsed ? "Expand sidebar" : "Collapse sidebar"}
      >
        {collapsed ? <PanelLeftOpen size={16} /> : <PanelLeftClose size={16} />}
      </button>
    </aside>
  );
}
