/**
 * Lancement d'une analyse : les options choisies partent au serveur (mode,
 * langue, recherche approfondie) et les options supplémentaires suivent la
 * tâche jusqu'à la fin de l'analyse.
 */
import { renderHook, act } from "@testing-library/react-native";

const mockAnalyze = jest.fn();
jest.mock("../../services/api", () => ({
  videoApi: { analyze: (...args: unknown[]) => mockAnalyze(...args) },
}));

import { useLaunchAnalysis } from "../useLaunchAnalysis";
import { useAnalysisStore } from "../../stores/analysisStore";
import { useAnalysisTasksStore } from "../../stores/analysisTasksStore";

describe("useLaunchAnalysis", () => {
  beforeEach(() => {
    mockAnalyze.mockReset().mockResolvedValue({ task_id: "task-1" });
    useAnalysisTasksStore.setState({ tasks: [], viewingId: null });
    useAnalysisStore.setState({
      options: { mode: "standard", language: "fr" },
    });
  });

  it("sends the chosen options and keeps the extras on the task", async () => {
    const { result } = renderHook(() => useLaunchAnalysis());

    let taskId = "";
    await act(async () => {
      taskId = await result.current({
        url: "https://www.youtube.com/watch?v=dQw4w9WgXcQ",
        platform: "youtube",
        options: {
          mode: "expert",
          language: "en",
          deepResearch: true,
          extras: { academic: true, factCheck: false, webEnrich: true },
        },
      });
    });

    expect(taskId).toBe("task-1");
    expect(mockAnalyze).toHaveBeenCalledWith({
      url: "https://www.youtube.com/watch?v=dQw4w9WgXcQ",
      mode: "expert",
      language: "en",
      category: "auto",
      deep_research: true,
    });
    const task = useAnalysisTasksStore.getState().tasks[0];
    expect(task.extras).toEqual({
      academic: true,
      factCheck: false,
      webEnrich: true,
    });
    // Les choix deviennent les valeurs par défaut du prochain lancement.
    expect(useAnalysisStore.getState().options).toMatchObject({
      mode: "expert",
      language: "en",
      deepResearch: true,
    });
  });

  it("reuses the saved options when relaunching without a choice", async () => {
    useAnalysisStore.setState({
      options: { mode: "accessible", language: "fr" },
    });
    const { result } = renderHook(() => useLaunchAnalysis());

    await act(async () => {
      await result.current({ url: "https://youtu.be/dQw4w9WgXcQ" });
    });

    expect(mockAnalyze).toHaveBeenCalledWith({
      url: "https://youtu.be/dQw4w9WgXcQ",
      mode: "accessible",
      language: "fr",
      category: "auto",
    });
    expect(useAnalysisTasksStore.getState().tasks[0].extras).toBeUndefined();
  });
});
