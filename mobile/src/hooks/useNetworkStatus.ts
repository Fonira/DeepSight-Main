/**
 * useNetworkStatus Hook
 *
 * Monitors network connectivity and provides offline handling.
 * Uses @react-native-community/netinfo.
 */

import { useState, useEffect, useCallback, useRef } from "react";
import { create } from "zustand";
import NetInfo, {
  NetInfoState,
  NetInfoStateType,
} from "@react-native-community/netinfo";

export interface NetworkStatus {
  isConnected: boolean;
  isInternetReachable: boolean | null;
  type: NetInfoStateType;
  isOffline: boolean;
  isWifi: boolean;
  isCellular: boolean;
}

interface UseNetworkStatusResult {
  status: NetworkStatus;
  refresh: () => Promise<void>;
}

const defaultStatus: NetworkStatus = {
  isConnected: true,
  isInternetReachable: null,
  type: NetInfoStateType.unknown,
  isOffline: false,
  isWifi: false,
  isCellular: false,
};

export function useNetworkStatus(): UseNetworkStatusResult {
  const [status, setStatus] = useState<NetworkStatus>(defaultStatus);
  const isMountedRef = useRef(true);

  const updateStatus = useCallback((state: NetInfoState) => {
    if (!isMountedRef.current) return;
    setStatus({
      isConnected: state.isConnected ?? false,
      isInternetReachable: state.isInternetReachable,
      type: state.type,
      isOffline: !state.isConnected || state.isInternetReachable === false,
      isWifi: state.type === NetInfoStateType.wifi,
      isCellular: state.type === NetInfoStateType.cellular,
    });
  }, []);

  const refresh = useCallback(async () => {
    const state = await NetInfo.fetch();
    updateStatus(state);
  }, [updateStatus]);

  useEffect(() => {
    isMountedRef.current = true;
    // Initial fetch
    NetInfo.fetch().then(updateStatus);

    // Subscribe to changes
    const unsubscribe = NetInfo.addEventListener(updateStatus);

    return () => {
      isMountedRef.current = false;
      unsubscribe();
    };
  }, [updateStatus]);

  return { status, refresh };
}

// ── Hors ligne : un seul abonnement NetInfo partagé ─────────────────────────
// Avant : chaque écran ouvrait son propre abonnement et recevait un nouvel
// objet à chaque événement réseau, d'où des rafales de rendus (pendant le
// scroll aussi). Les écrans ne re-rendent plus que si hors ligne change.

const useOfflineStore = create<{ isOffline: boolean }>(() => ({
  isOffline: false,
}));

let offlineSubscribers = 0;
let stopOfflineListener: (() => void) | null = null;

export function isOfflineState(state: NetInfoState): boolean {
  return !state.isConnected || state.isInternetReachable === false;
}

function setOffline(state: NetInfoState) {
  const next = isOfflineState(state);
  if (useOfflineStore.getState().isOffline !== next) {
    useOfflineStore.setState({ isOffline: next });
  }
}

function retainOfflineListener() {
  offlineSubscribers += 1;
  if (offlineSubscribers === 1) {
    NetInfo.fetch()
      .then(setOffline)
      .catch(() => {});
    stopOfflineListener = NetInfo.addEventListener(setOffline);
  }
}

function releaseOfflineListener() {
  offlineSubscribers = Math.max(0, offlineSubscribers - 1);
  if (offlineSubscribers === 0 && stopOfflineListener) {
    stopOfflineListener();
    stopOfflineListener = null;
  }
}

/**
 * Simple hook for just getting offline status (shared subscription)
 */
export function useIsOffline(): boolean {
  useEffect(() => {
    retainOfflineListener();
    return releaseOfflineListener;
  }, []);
  return useOfflineStore((s) => s.isOffline);
}

export default useNetworkStatus;
