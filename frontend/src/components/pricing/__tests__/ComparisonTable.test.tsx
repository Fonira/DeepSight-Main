import { describe, it, expect } from "vitest";
import { render, screen } from "@testing-library/react";
import { ComparisonTable } from "../ComparisonTable";

describe("ComparisonTable", () => {
  it("renders 3 columns (free, pro, expert) + features column", () => {
    render(<ComparisonTable cycle="monthly" />);
    // Headers : 3 plans
    expect(
      screen.getByRole("columnheader", { name: /Gratuit/i }),
    ).toBeInTheDocument();
    expect(
      screen.getByRole("columnheader", { name: /^Pro/ }),
    ).toBeInTheDocument();
    expect(
      screen.getByRole("columnheader", { name: /^Expert/ }),
    ).toBeInTheDocument();
  });

  it("lists the per-video Tutor instead of voice minutes", () => {
    render(<ComparisonTable cycle="monthly" />);
    expect(screen.getByText(/Tuteur IA par vidéo/i)).toBeInTheDocument();
    expect(screen.queryByText(/min\/mois/i)).not.toBeInTheDocument();
    expect(screen.queryByText(/ElevenLabs/i)).not.toBeInTheDocument();
  });

  it("shows monthly prices when cycle=monthly", () => {
    render(<ComparisonTable cycle="monthly" />);
    expect(screen.getByText(/8[,.]?99/)).toBeInTheDocument();
    expect(screen.getByText(/19[,.]?99/)).toBeInTheDocument();
  });

  it("shows yearly prices when cycle=yearly", () => {
    render(<ComparisonTable cycle="yearly" />);
    expect(screen.getByText(/89[,.]?90/)).toBeInTheDocument();
    expect(screen.getByText(/199[,.]?90/)).toBeInTheDocument();
  });

  it("highlights popular badge on Pro", () => {
    render(<ComparisonTable cycle="monthly" />);
    expect(screen.getByText(/populaire/i)).toBeInTheDocument();
  });
});
