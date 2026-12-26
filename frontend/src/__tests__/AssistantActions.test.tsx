import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { LeftAIPanel } from "@/components/workspace/LeftAIPanel";
import { askAgent } from "@/services/aiService";

vi.mock("@/services/aiService", () => ({ askAgent: vi.fn() }));

const reply = {
  answer: "ok",
  tools_used: [],
  actions: [
    { type: "change_city", target: "Mumbai", confirm: true },
    { type: "set_layer", target: "roads", enabled: false },
  ],
} as any;

function setup() {
  vi.mocked(askAgent).mockResolvedValue(reply);
  const act = vi.fn(async (a: any) => `did ${a.type}`);
  const props = {
    ollama: { status: { reachable: true, model_available: true } } as any,
    activeLocation: { name: "Pune" } as any,
    collapsed: false, onToggleCollapse: vi.fn(), onOpenSettings: vi.fn(), onAssistantAction: act,
  };
  const view = render(<LeftAIPanel {...props} />);
  const input = screen.getByLabelText("Message TERRAIN AI Assistant");
  fireEvent.change(input, { target: { value: "go" } });
  fireEvent.submit(input.closest("form")!);
  return { act, view, props };
}

describe("assistant actions", () => {
  it("runs layer changes at once and city changes only after Confirm, once", async () => {
    const { act } = setup();
    const confirm = await screen.findByRole("button", { name: "Confirm" });
    expect(act.mock.calls.map(([a]) => a.type)).toEqual(["set_layer"]);
    fireEvent.click(confirm);
    expect(await screen.findByText("did change_city")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Confirm" })).toBeNull();
    expect(act).toHaveBeenCalledTimes(2);
  });

  it("drops a confirmation on Cancel or when the city changes", async () => {
    const first = setup();
    fireEvent.click(await screen.findByRole("button", { name: "Cancel" }));
    expect(first.act).toHaveBeenCalledTimes(1);
    first.view.unmount();
    const second = setup();
    await screen.findByRole("button", { name: "Confirm" });
    second.view.rerender(<LeftAIPanel {...second.props} activeLocation={{ name: "Delhi" } as any} />);
    expect(screen.queryByRole("button", { name: "Confirm" })).toBeNull();
  });
});
