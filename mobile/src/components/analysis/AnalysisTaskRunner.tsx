/**
 * AnalysisTaskRunner — suit les analyses en cours, où que soit l'utilisateur.
 *
 * Monté une seule fois à la racine (connecté). Pour chaque tâche « running »
 * du store, un `createStatusPoller` interroge /api/videos/status/{task_id}
 * tant que l'app est au premier plan (arrêt en arrière-plan, reprise au
 * retour ; l'app fermée, c'est la notification push du serveur qui prévient).
 *
 * À la fin : l'analyse est chargée (cache React Query prêt pour l'écran), la
 * bibliothèque est rafraîchie et un toast « Analyse prête — Voir » s'affiche,
 * sauf si l'utilisateur regarde déjà cette analyse.
 */

import { useCallback, useEffect, useRef, useState } from "react";
import { AppState, type AppStateStatus } from "react-native";
import { router } from "expo-router";
import { useQueryClient } from "@tanstack/react-query";
import { videoApi, historyApi } from "../../services/api";
import { resetCircuitBreaker } from "../../services/RetryService";
import { runAnalysisExtras } from "@/services/analysisExtras";
import { hasExtras } from "@/utils/launchOptions";
import { useAnalysisTasksStore } from "../../stores/analysisTasksStore";
import { useAuth } from "../../contexts/AuthContext";
import { useLanguage } from "../../contexts/LanguageContext";
import { useToast } from "../ui/Toast";
import {
  createStatusPoller,
  type PollerOutcome,
  type StatusPoller,
} from "./statusPoller";

/** Après une coupure réseau, on retente le suivi au bout de 30 s. */
export const CONNECTION_RETRY_MS = 30_000;

/**
 * Suivi actif sauf en arrière-plan (« inactive » = transition passagère,
 * état inconnu au démarrage = premier plan).
 */
function isForeground(state: AppStateStatus | null | undefined): boolean {
  return state !== "background";
}

export function AnalysisTaskRunner(): null {
  const { isAuthenticated, isLoading } = useAuth();
  const { tr } = useLanguage();
  const { showToast } = useToast();
  const queryClient = useQueryClient();

  // Clé stable : la liste des tâches en cours (pas les progressions).
  const runningKey = useAnalysisTasksStore((s) =>
    s.tasks
      .filter((t) => t.status === "running")
      .map((t) => t.taskId)
      .join(","),
  );
  const [appActive, setAppActive] = useState(() =>
    isForeground(AppState.currentState),
  );
  const [retryTick, setRetryTick] = useState(0);
  const pollers = useRef(new Map<string, StatusPoller>());
  const retryTimer = useRef<ReturnType<typeof setTimeout> | null>(null);

  useEffect(() => {
    const sub = AppState.addEventListener("change", (s: AppStateStatus) => {
      setAppActive(isForeground(s));
    });
    return () => sub.remove();
  }, []);

  // Déconnexion : les tâches d'un compte ne doivent pas suivre le suivant.
  useEffect(() => {
    if (!isLoading && !isAuthenticated) {
      useAnalysisTasksStore.setState({ tasks: [], viewingId: null });
    }
  }, [isAuthenticated, isLoading]);

  useEffect(() => {
    useAnalysisTasksStore.getState().prune();
  }, []);

  const handleOutcome = useCallback(
    async (taskId: string, outcome: PollerOutcome) => {
      const store = useAnalysisTasksStore.getState();
      const viewing = store.viewingId;

      switch (outcome.type) {
        case "completed": {
          let summaryId =
            outcome.summaryId !== undefined && outcome.summaryId !== null
              ? String(outcome.summaryId)
              : undefined;
          if (!summaryId) {
            // Rare : pas de summary_id dans la réponse → la plus récente.
            try {
              const history = await historyApi.getHistory(1, 1);
              summaryId = history.items[0]?.id;
            } catch {
              /* le résumé restera accessible depuis la bibliothèque */
            }
          }
          let title: string | undefined;
          let thumbnail: string | undefined;
          if (summaryId) {
            // Des échecs pendant l'analyse ne doivent pas bloquer la lecture.
            resetCircuitBreaker(`/api/videos/summary/${summaryId}`);
            try {
              const summary = await videoApi.getSummary(summaryId);
              title = summary.title;
              thumbnail = summary.thumbnail;
              queryClient.setQueryData(["summary", summaryId], summary);
            } catch {
              /* l'écran d'analyse rechargera */
            }
          }
          useAnalysisTasksStore
            .getState()
            .completeTask(taskId, { summaryId, title, thumbnail });
          // Options supplémentaires choisies au lancement.
          const extras = useAnalysisTasksStore
            .getState()
            .tasks.find((t) => t.taskId === taskId)?.extras;
          if (summaryId && hasExtras(extras)) {
            runAnalysisExtras(summaryId, extras!);
          }
          void queryClient.invalidateQueries({ queryKey: ["library"] });
          void queryClient.invalidateQueries({ queryKey: ["history"] });

          const isViewing =
            viewing === taskId || (summaryId && viewing === summaryId);
          if (!isViewing && summaryId) {
            const openId = summaryId;
            showToast(
              title
                ? tr(`Analyse prête : ${title}`, `Analysis ready: ${title}`)
                : tr("Ton analyse est prête", "Your analysis is ready"),
              "success",
              {
                duration: 6000,
                action: {
                  label: tr("Voir", "View"),
                  onPress: () => {
                    useAnalysisTasksStore.getState().markSeen(openId);
                    router.push({
                      pathname: "/(tabs)/analysis/[id]",
                      params: { id: openId },
                    });
                  },
                },
              },
            );
          }
          break;
        }
        case "failed":
        case "notFound": {
          const message =
            outcome.type === "failed" && outcome.message
              ? outcome.message
              : outcome.type === "notFound"
                ? tr(
                    "L'analyse a été interrompue (serveur redémarré). Relance-la.",
                    "The analysis was interrupted (server restart). Start it again.",
                  )
                : tr("L'analyse a échoué.", "The analysis failed.");
          useAnalysisTasksStore.getState().failTask(taskId, message);
          if (viewing !== taskId) {
            showToast(
              tr("Une analyse a échoué", "An analysis failed"),
              "error",
              {
                duration: 6000,
                action: {
                  label: tr("Voir", "View"),
                  onPress: () =>
                    router.push({
                      pathname: "/(tabs)/analysis/[id]",
                      params: { id: taskId },
                    }),
                },
              },
            );
          }
          break;
        }
        case "cancelled":
          useAnalysisTasksStore.getState().removeTask(taskId);
          break;
        case "connectionLost":
          // L'analyse continue côté serveur : on retentera plus tard.
          if (retryTimer.current) clearTimeout(retryTimer.current);
          retryTimer.current = setTimeout(
            () => setRetryTick((n) => n + 1),
            CONNECTION_RETRY_MS,
          );
          break;
      }
    },
    [queryClient, showToast, tr],
  );

  const handleOutcomeRef = useRef(handleOutcome);
  handleOutcomeRef.current = handleOutcome;

  useEffect(() => {
    const map = pollers.current;
    const running = runningKey ? runningKey.split(",") : [];
    const shouldPoll = appActive && isAuthenticated;

    for (const [taskId, poller] of map) {
      if (!shouldPoll || !running.includes(taskId)) {
        poller.stop();
        map.delete(taskId);
      }
    }
    if (!shouldPoll) return;

    for (const taskId of running) {
      if (map.has(taskId)) continue;
      const poller = createStatusPoller({
        taskId,
        getStatus: (id) => videoApi.getStatus(id),
        onProgress: (progress) => {
          useAnalysisTasksStore.getState().updateProgress(taskId, progress);
        },
        onOutcome: (outcome) => {
          map.delete(taskId);
          void handleOutcomeRef.current(taskId, outcome);
        },
      });
      map.set(taskId, poller);
      poller.start();
    }
  }, [runningKey, appActive, isAuthenticated, retryTick]);

  useEffect(
    () => () => {
      for (const poller of pollers.current.values()) poller.stop();
      pollers.current.clear();
      if (retryTimer.current) clearTimeout(retryTimer.current);
    },
    [],
  );

  return null;
}

export default AnalysisTaskRunner;
