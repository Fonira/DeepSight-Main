import {
  routeForNotification,
  isAnalysisNotification,
} from "../notificationRoutes";

describe("routeForNotification", () => {
  it("ouvre l'analyse terminée", () => {
    expect(
      routeForNotification({
        type: "analysis_complete",
        summaryId: "123",
        videoId: "abc",
        screen: "Analysis",
      }),
    ).toEqual({ pathname: "/(tabs)/analysis/[id]", params: { id: "123" } });
  });

  it("accepte un summary_id numérique et le fact-check", () => {
    expect(
      routeForNotification({ type: "factcheck_complete", summary_id: 7 }),
    ).toEqual({ pathname: "/(tabs)/analysis/[id]", params: { id: "7" } });
  });

  it("ramène à l'accueil après un échec", () => {
    expect(
      routeForNotification({ type: "analysis_failed", screen: "Dashboard" }),
    ).toEqual({ pathname: "/(tabs)" });
  });

  it("ignore les données invalides", () => {
    expect(routeForNotification(null)).toBeNull();
    expect(routeForNotification({ type: "analysis_complete" })).toBeNull();
    expect(
      routeForNotification({ type: "analysis_complete", summaryId: "../x" }),
    ).toBeNull();
    expect(routeForNotification({ type: "credits_low" })).toBeNull();
  });
});

describe("isAnalysisNotification", () => {
  it("reconnaît les notifications d'analyse", () => {
    expect(isAnalysisNotification({ type: "analysis_complete" })).toBe(true);
    expect(isAnalysisNotification({ type: "analysis_failed" })).toBe(true);
    expect(isAnalysisNotification({ type: "factcheck_complete" })).toBe(false);
    expect(isAnalysisNotification(undefined)).toBe(false);
  });
});
