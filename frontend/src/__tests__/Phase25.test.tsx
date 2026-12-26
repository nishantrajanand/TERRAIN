import { act, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { renderHook } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { LeftAIPanel } from "@/components/workspace/LeftAIPanel";
import { MessageContent } from "@/components/workspace/MessageContent";
import { useCollapseOnNarrow } from "@/hooks/useCollapseOnNarrow";
import { LeftSidebar } from "@/layouts/LeftSidebar";
import * as ai from "@/services/aiService";

const ollama = { status: { reachable: true, model_available: true, status: "ok", selected_model: "m" } } as any;
const panel = (extra = {}) => (
  <LeftAIPanel ollama={ollama} activeLocation={null} collapsed={false} onToggleCollapse={vi.fn()} onOpenSettings={vi.fn()} {...extra} />
);

describe("assistant", () => {
  it("renders lists and code without injecting HTML", () => {
    const { container } = render(<MessageContent text={"- depth `0.4 m`\n<img src=x>"} />);
    expect(screen.getByText("0.4 m").tagName).toBe("CODE");
    expect(container.querySelector("img")).toBeNull();
  });

  it("shows loading, then an error that can be retried", async () => {
    let fail!: (e: Error) => void;
    const ask = vi.spyOn(ai, "askAgent")
      .mockImplementationOnce(() => new Promise((_, reject) => { fail = reject; }))
      .mockResolvedValueOnce({ answer: "Recovered", tools_used: [], actions: [] } as any);
    const user = userEvent.setup();
    render(panel());
    await user.type(screen.getByLabelText("Message TERRAIN AI Assistant"), "hello{Enter}");
    expect(screen.getByRole("status")).toHaveTextContent("Waiting");
    await act(async () => fail(new Error("Model timed out")));
    expect(screen.getByRole("alert")).toHaveTextContent("Model timed out");
    await user.click(screen.getByRole("button", { name: /Retry/ }));
    expect(await screen.findByText("Recovered")).toBeInTheDocument();
    expect(screen.getAllByText("hello")).toHaveLength(1);
    ask.mockRestore();
  });

  it("closes the drawer with Escape on narrow screens", async () => {
    window.innerWidth = 820;
    const close = vi.fn();
    render(panel({ onToggleCollapse: close }));
    await userEvent.type(screen.getByLabelText("Message TERRAIN AI Assistant"), "{Escape}");
    expect(close).toHaveBeenCalled();
    window.innerWidth = 1024;
  });
});

describe("responsive layout", () => {
  it("collapses once when crossing below the breakpoint", () => {
    window.innerWidth = 1280;
    const collapse = vi.fn();
    renderHook(() => useCollapseOnNarrow(collapse));
    for (const w of [820, 800]) { window.innerWidth = w; window.dispatchEvent(new Event("resize")); }
    expect(collapse).toHaveBeenCalledTimes(1);
    window.innerWidth = 1024;
  });

  it("keeps sidebar buttons labelled when collapsed", async () => {
    const select = vi.fn();
    render(<LeftSidebar active="explore" collapsed onToggleCollapse={vi.fn()} onSelect={select} />);
    await userEvent.click(screen.getByRole("button", { name: "Disasters" }));
    expect(select).toHaveBeenCalledWith("disasters");
  });
});
