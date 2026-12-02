/**
 * usePushPermissionPrompt — proposer d'activer les notifications au bon
 * moment (pendant une analyse : « on te prévient quand c'est prêt »).
 *
 *   - "granted"     : rien à proposer
 *   - "askable"     : la demande système peut s'afficher
 *   - "blocked"     : refusé une fois sur iOS → ouvrir les Réglages
 *   - "unavailable" : Expo Go ou simulateur (pas de notification push)
 *
 * Une fois accordée, le jeton push est enregistré auprès du serveur (comme
 * après la connexion).
 */

import { useCallback, useEffect, useState } from "react";
import { Linking, Platform } from "react-native";
import * as Notifications from "expo-notifications";
import * as Device from "expo-device";
import { isExpoGo } from "../utils/runtime";
import { notificationsApi } from "../services/api";
import {
  getPushToken,
  requestNotificationPermissions,
  setupNotificationChannels,
} from "../services/notifications";

export type PushPermissionState =
  | "checking"
  | "granted"
  | "askable"
  | "blocked"
  | "unavailable";

export function usePushPermissionPrompt() {
  const [state, setState] = useState<PushPermissionState>("checking");

  const refresh = useCallback(async () => {
    if (isExpoGo || !Device.isDevice) {
      setState("unavailable");
      return;
    }
    try {
      const { status, canAskAgain } = await Notifications.getPermissionsAsync();
      if (status === "granted") setState("granted");
      else setState(canAskAgain ? "askable" : "blocked");
    } catch {
      setState("unavailable");
    }
  }, []);

  useEffect(() => {
    void refresh();
  }, [refresh]);

  const enable = useCallback(async () => {
    if (state === "blocked") {
      await Linking.openSettings().catch(() => {});
      return;
    }
    if (state !== "askable") return;
    const granted = await requestNotificationPermissions();
    if (!granted) {
      await refresh();
      return;
    }
    setState("granted");
    try {
      await setupNotificationChannels();
      const token = await getPushToken();
      if (token) await notificationsApi.registerPushToken(token, Platform.OS);
    } catch {
      // Best effort : la connexion suivante réessaiera l'enregistrement.
    }
  }, [state, refresh]);

  return { state, enable, refresh };
}
