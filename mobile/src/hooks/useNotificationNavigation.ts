/**
 * useNotificationNavigation — ouvrir le bon écran quand l'utilisateur touche
 * une notification push (analyse terminée → l'analyse).
 *
 * Couvre l'app ouverte (listener) et le démarrage à froid (dernière réponse,
 * effacée une fois traitée pour ne pas rouvrir l'analyse à chaque lancement).
 */

import { useEffect } from "react";
import * as Notifications from "expo-notifications";
import { router } from "expo-router";
import { isExpoGo } from "../utils/runtime";
import { routeForNotification } from "../utils/notificationRoutes";
import { useAnalysisTasksStore } from "../stores/analysisTasksStore";

function openFromResponse(response: Notifications.NotificationResponse | null) {
  const data = response?.notification?.request?.content?.data as
    | Record<string, unknown>
    | undefined;
  const route = routeForNotification(data);
  if (!route) return;
  if (route.pathname === "/(tabs)/analysis/[id]") {
    useAnalysisTasksStore.getState().markSeen(route.params.id);
  }
  router.push(route as never);
}

export function useNotificationNavigation(enabled: boolean): void {
  useEffect(() => {
    if (!enabled || isExpoGo) return;
    let active = true;

    Notifications.getLastNotificationResponseAsync()
      .then((response) => {
        if (!active || !response) return;
        openFromResponse(response);
        return Notifications.clearLastNotificationResponseAsync();
      })
      .catch(() => {});

    const subscription = Notifications.addNotificationResponseReceivedListener(
      (response) => {
        openFromResponse(response);
        Notifications.clearLastNotificationResponseAsync().catch(() => {});
      },
    );

    return () => {
      active = false;
      subscription.remove();
    };
  }, [enabled]);
}
