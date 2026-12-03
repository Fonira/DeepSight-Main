/**
 * AnalysisTaskRunner — suit les analyses en cours depuis la racine de l'app.
 *
 * Vérifie : fin d'analyse → tâche terminée avec son résumé + toast « Voir » ;
 * pas de toast pour l'analyse affichée ; échec → tâche en échec ; l'app en
 * arrière-plan → plus d'appels au serveur.
 */

import React from "react";
import { AppState } from "react-native";
import { render, waitFor, act } from "@testing-library/react-native";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { AnalysisTaskRunner } from "../AnalysisTaskRunner";
import {
  useAnalysisTasksStore,
  selectTask,
} from "../../../stores/analysisTasksStore";
import { videoApi } from "../../../services/api";

jest.mock("expo-router", () => ({ router: { push: jest.fn() } }));

jest.mock("../../../services/api", () => ({
  videoApi: { getStatus: jest.fn(), getSummary: jest.fn() },
  historyApi: { getHistory: jest.fn() },
}));

jest.mock("../../../services/RetryService", () => ({
  CIRCUIT_OPEN_CODE: "CIRCUIT_OPEN",
  resetCircuitBreaker: jest.fn(),
}));

jest.mock("../../../contexts/AuthContext", () => ({
  useAuth: () => ({ isAuthenticated: true, isLoading: false }),
}));

jest.mock("../../../contexts/LanguageContext", () => ({
  useLanguage: () => ({ tr: (fr: string) => fr }),
}));

const mockShowToast = jest.fn();
jest.mock("../../ui/Toast", () => ({
  useToast: () => ({ showToast: mockShowToast, hideToast: jest.fn() }),
}));

const getStatus = videoApi.getStatus as jest.Mock;
const getSummary = videoApi.getSummary as jest.Mock;

let client: QueryClient;

function renderRunner() {
  // gcTime infini : pas de minuteur de nettoyage qui garderait Jest ouvert.
  client = new QueryClient({
    defaultOptions: {
      queries: { retry: false, gcTime: Infinity },
      mutations: { gcTime: Infinity },
    },
  });
  return render(
    <QueryClientProvider client={client}>
      <AnalysisTaskRunner />
    </QueryClientProvider>,
  );
}

describe("AnalysisTaskRunner", () => {
  beforeEach(() => {
    jest.clearAllMocks();
    useAnalysisTasksStore.setState({ tasks: [], viewingId: null });
  });

  afterEach(() => {
    client?.clear();
  });

  it("termine la tâche et propose d'ouvrir l'analyse", async () => {
    getStatus.mockResolvedValue({
      status: "completed",
      progress: 100,
      summary_id: "42",
    });
    getSummary.mockResolvedValue({ id: "42", title: "Ma vidéo" });
    useAnalysisTasksStore
      .getState()
      .startTask({ taskId: "t1", url: "https://youtu.be/x" });

    renderRunner();

    await waitFor(() =>
      expect(selectTask(useAnalysisTasksStore.getState(), "t1")?.status).toBe(
        "completed",
      ),
    );
    expect(selectTask(useAnalysisTasksStore.getState(), "t1")).toMatchObject({
      summaryId: "42",
      title: "Ma vidéo",
    });
    expect(mockShowToast).toHaveBeenCalledWith(
      "Analyse prête : Ma vidéo",
      "success",
      expect.objectContaining({
        action: expect.objectContaining({ label: "Voir" }),
      }),
    );
  });

  it("ne montre pas de toast pour l'analyse affichée", async () => {
    getStatus.mockResolvedValue({
      status: "completed",
      progress: 100,
      summary_id: "42",
    });
    getSummary.mockResolvedValue({ id: "42", title: "Ma vidéo" });
    useAnalysisTasksStore.getState().startTask({ taskId: "t1", url: "u" });
    useAnalysisTasksStore.getState().setViewing("t1");

    renderRunner();

    await waitFor(() =>
      expect(selectTask(useAnalysisTasksStore.getState(), "t1")?.status).toBe(
        "completed",
      ),
    );
    expect(mockShowToast).not.toHaveBeenCalled();
  });

  it("passe la tâche en échec après des statuts « failed »", async () => {
    getStatus.mockResolvedValue({
      status: "failed",
      progress: 10,
      error: "Vidéo privée",
    });
    useAnalysisTasksStore.getState().startTask({ taskId: "t2", url: "u" });

    jest.useFakeTimers();
    try {
      renderRunner();
      // 3 statuts « failed » consécutifs (statusPoller), 3 s d'écart.
      for (let i = 0; i < 4; i++) {
        await act(async () => {
          await Promise.resolve();
          jest.advanceTimersByTime(3000);
        });
      }
    } finally {
      jest.useRealTimers();
    }

    await waitFor(() =>
      expect(selectTask(useAnalysisTasksStore.getState(), "t2")).toMatchObject({
        status: "failed",
        error: "Vidéo privée",
      }),
    );
  });

  it("n'interroge pas le serveur quand l'app est en arrière-plan", async () => {
    const listeners: Array<(state: string) => void> = [];
    const addSpy = jest
      .spyOn(AppState, "addEventListener")
      .mockImplementation((_event, handler) => {
        listeners.push(handler as (state: string) => void);
        return { remove: jest.fn() } as never;
      });
    getStatus.mockResolvedValue({ status: "processing", progress: 30 });
    useAnalysisTasksStore.getState().startTask({ taskId: "t3", url: "u" });

    renderRunner();
    await waitFor(() => expect(getStatus).toHaveBeenCalled());

    act(() => listeners.forEach((l) => l("background")));
    const callsWhenBackgrounded = getStatus.mock.calls.length;
    await new Promise((r) => setTimeout(r, 50));
    expect(getStatus.mock.calls.length).toBe(callsWhenBackgrounded);

    addSpy.mockRestore();
  });
});
