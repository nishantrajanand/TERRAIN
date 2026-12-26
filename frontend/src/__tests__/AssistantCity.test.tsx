import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { expect, it, vi } from "vitest";
import { LeftAIPanel } from "@/components/workspace/LeftAIPanel";
import { askAgent } from "@/services/aiService";

vi.mock("@/services/aiService", () => ({ askAgent: vi.fn() }));

it("sends the city selected at the time of each question", async () => {
  vi.mocked(askAgent).mockResolvedValue({ answer: "ok", tools_used: [], actions: [] } as any);
  const props = (name: string) => ({
    ollama: { status: { reachable: true, model_available: true } } as any,
    activeLocation: { name } as any,
    collapsed: false, onToggleCollapse: vi.fn(), onOpenSettings: vi.fn(), onAssistantAction: vi.fn(),
  });
  const view = render(<LeftAIPanel {...props("Pune")} />);
  const cities = ["Pune", "New York", "London", "Pune"];
  for (const [i, city] of cities.entries()) {
    view.rerender(<LeftAIPanel {...props(city)} />);
    const input = screen.getByLabelText("Message TERRAIN AI Assistant");
    await waitFor(() => expect(input).not.toBeDisabled());
    fireEvent.change(input, { target: { value: "What city am I currently viewing?" } });
    fireEvent.submit(input.closest("form")!);
    await waitFor(() => expect(askAgent).toHaveBeenCalledTimes(i + 1));
    expect(vi.mocked(askAgent).mock.calls[i][1]).toBe(city);
  }
});
