// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { ConfirmationSlip } from "@/components/chat/confirmation-slip";

const confirmation = {
  confirmation_id: "b732fbb8-ca4b-4916-a154-0d406376cda9",
  action: "block_card" as const,
  confirmation: "Block your Visa card ending 1234?",
  args: { card_id: "e12cdb4b-2780-4a74-bae5-a61cb1d722b4" },
  status: "waiting" as const,
};

afterEach(cleanup);

describe("authorisation slip", () => {
  it("sends no decision until the customer explicitly clicks Confirm", () => {
    const onDecision = vi.fn();
    render(<ConfirmationSlip confirmation={confirmation} onDecision={onDecision} />);

    expect(onDecision).not.toHaveBeenCalled();
    fireEvent.click(screen.getByRole("button", { name: "Block card" }));
    expect(onDecision).toHaveBeenCalledExactlyOnceWith(true);
  });

  it("sends false only when Cancel is explicitly clicked", () => {
    const onDecision = vi.fn();
    render(<ConfirmationSlip confirmation={confirmation} onDecision={onDecision} />);

    fireEvent.click(screen.getByRole("button", { name: "Cancel" }));
    expect(onDecision).toHaveBeenCalledExactlyOnceWith(false);
  });
});
