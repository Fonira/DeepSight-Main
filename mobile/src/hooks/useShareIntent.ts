/**
 * 🔗 useDeepSightShareIntent — Receive shared videos from YouTube/TikTok
 *
 * Flow: YouTube/TikTok → Share → DeepSight → /share-target, which starts the
 * full analysis right away (no choice screen).
 *
 * Uses expo-share-intent (ACTION_SEND on Android, Share Extension on iOS).
 * The payload is read from the single <ShareIntentProvider> mounted in the root
 * layout (useShareIntentContext) — calling expo's useShareIntent() a second
 * time here registered a second native listener that raced the provider's.
 * On iOS the extension reopens the app with `deepsight://dataUrl=deepsightShareKey`;
 * app/+native-intent.tsx keeps expo-router from treating it as a route.
 *
 * Requires: expo-share-intent (dev/production builds, NOT Expo Go).
 */

import { useEffect, useRef } from "react";
import { Alert } from "react-native";
import { useRouter } from "expo-router";
import { useShareIntentContext } from "expo-share-intent";
import AsyncStorage from "@react-native-async-storage/async-storage";
import {
  extractSharedVideoUrl,
  normalizeVideoUrl,
} from "../utils/urlNormalizer";
import { useAuth } from "../contexts/AuthContext";

export const PENDING_SHARE_URL_KEY = "deepsight_pending_share_url";

/** A share kept while the user signs in is dropped after this delay. */
const PENDING_SHARE_MAX_AGE_MS = 30 * 60 * 1000;
/** iOS can deliver the same share twice (URL event + app becoming active). */
const DUPLICATE_SHARE_WINDOW_MS = 5000;

/**
 * Extract the first valid YouTube/TikTok URL from a free-text payload, as a
 * canonical URL without tracking parameters.
 * Handles "Regarde ! https://vm.tiktok.com/abc #fun" style shares.
 */
export function extractUrlFromText(
  text: string | null | undefined,
): string | null {
  return extractSharedVideoUrl(text)?.canonicalUrl ?? null;
}

/** Keep a shared video while the user signs in (expires after 30 min). */
export async function savePendingShareUrl(url: string): Promise<void> {
  try {
    await AsyncStorage.setItem(
      PENDING_SHARE_URL_KEY,
      JSON.stringify({ url, savedAt: Date.now() }),
    );
  } catch {
    // Storage unavailable: the share is simply lost after login.
  }
}

/** Read and delete the pending share; null if absent, expired or invalid. */
export async function takePendingShareUrl(): Promise<string | null> {
  let raw: string | null = null;
  try {
    raw = await AsyncStorage.getItem(PENDING_SHARE_URL_KEY);
    if (raw !== null) await AsyncStorage.removeItem(PENDING_SHARE_URL_KEY);
  } catch {
    return null;
  }
  if (!raw) return null;
  try {
    const parsed: unknown = JSON.parse(raw);
    if (!parsed || typeof parsed !== "object") return null;
    const { url, savedAt } = parsed as { url?: unknown; savedAt?: unknown };
    if (typeof url !== "string" || typeof savedAt !== "number") return null;
    if (Date.now() - savedAt > PENDING_SHARE_MAX_AGE_MS) return null;
    return normalizeVideoUrl(url)?.canonicalUrl ?? null;
  } catch {
    // Older app versions stored the bare URL with no date: treat as expired.
    return null;
  }
}

/**
 * Handle incoming shared content. Call once, in the root RootNavigator.
 *
 * - Waits until the auth state is known (cold start from the share sheet).
 * - Not signed in: keeps the URL (30 min) and opens /(auth); RootNavigator
 *   resumes /share-target after login.
 * - Signed in: opens /share-target, which launches the analysis.
 */
export function useDeepSightShareIntent(): void {
  const router = useRouter();
  const { isAuthenticated, isLoading } = useAuth();
  const { hasShareIntent, shareIntent, resetShareIntent, error } =
    useShareIntentContext();
  const lastShare = useRef<{ url: string; at: number } | null>(null);

  useEffect(() => {
    if (!hasShareIntent || isLoading) return;

    const found =
      extractSharedVideoUrl(shareIntent?.webUrl) ??
      extractSharedVideoUrl(shareIntent?.text);
    resetShareIntent();

    if (!found) {
      if (__DEV__) {
        console.log("[ShareIntent] No YouTube/TikTok video in shared content", {
          type: shareIntent?.type,
        });
      }
      Alert.alert(
        "Lien non pris en charge",
        "DeepSight analyse les vidéos YouTube, TikTok, Instagram et Facebook. Partage une vidéo depuis l'une de ces apps.",
      );
      return;
    }

    const url = found.canonicalUrl;
    const now = Date.now();
    const previous = lastShare.current;
    if (
      previous &&
      previous.url === url &&
      now - previous.at < DUPLICATE_SHARE_WINDOW_MS
    ) {
      return;
    }
    lastShare.current = { url, at: now };

    if (!isAuthenticated) {
      void savePendingShareUrl(url);
      router.replace("/(auth)");
      return;
    }
    router.push({ pathname: "/share-target", params: { url } } as never);
  }, [
    hasShareIntent,
    shareIntent,
    isAuthenticated,
    isLoading,
    resetShareIntent,
    router,
  ]);

  useEffect(() => {
    if (error && __DEV__) {
      console.warn("[ShareIntent] Error:", error);
    }
  }, [error]);
}

export { useDeepSightShareIntent as useShareIntent };
