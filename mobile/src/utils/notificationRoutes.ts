/**
 * Où ouvrir l'app quand l'utilisateur touche une notification push.
 *
 * Données envoyées par le backend (core/push_notifications.py,
 * notifications/router.py) :
 *   - analysis_complete  : { summaryId, videoId, screen: "Analysis" }
 *   - factcheck_complete : { summaryId, screen: "Analysis" }
 *   - analysis_failed    : { screen: "Dashboard" }
 */

export type NotificationRoute =
  | { pathname: "/(tabs)/analysis/[id]"; params: { id: string } }
  | { pathname: "/(tabs)" };

export function routeForNotification(
  data: Record<string, unknown> | null | undefined,
): NotificationRoute | null {
  if (!data || typeof data !== "object") return null;
  const type = typeof data.type === "string" ? data.type : "";
  const rawId = data.summaryId ?? data.summary_id;
  const summaryId =
    typeof rawId === "string" || typeof rawId === "number"
      ? String(rawId).trim()
      : "";

  if (
    (type === "analysis_complete" || type === "factcheck_complete") &&
    /^\d+$/.test(summaryId)
  ) {
    return {
      pathname: "/(tabs)/analysis/[id]",
      params: { id: summaryId },
    };
  }
  if (type === "analysis_failed") {
    return { pathname: "/(tabs)" };
  }
  return null;
}

/** Notifications d'analyse : au premier plan, le toast de l'app suffit. */
export function isAnalysisNotification(
  data: Record<string, unknown> | null | undefined,
): boolean {
  const type = data && typeof data.type === "string" ? data.type : "";
  return type === "analysis_complete" || type === "analysis_failed";
}
